
"""Dedicated bounded career collection scheduler."""

import json
import time
import socket

from datetime import datetime, timezone

from app.core.config import get_settings

from .opportunity_engine import (
    PREFIX,
    SOURCES,
    refresh
)

from .pipeline import redis_client


INTERVAL_SECONDS = 7200
RETRY_SECONDS = 900
TICK_SECONDS = 30

HEARTBEAT_KEY = PREFIX + "scheduler-heartbeat"


def now():

    return datetime.now(timezone.utc)


def log(event, **extra):

    print(
        json.dumps({
            "event": event,
            "timestamp": now().isoformat(),
            **extra
        }),
        flush=True
    )


def heartbeat(state, next_run=None):

    client = redis_client()

    try:

        client.setex(
            HEARTBEAT_KEY,
            300,
            json.dumps({
                "state": state,
                "worker": socket.gethostname(),
                "observed_at": now().isoformat(),
                "next_run": (
                    datetime.fromtimestamp(
                        next_run,
                        timezone.utc
                    ).isoformat()
                    if next_run else None
                ),
                "interval_seconds": INTERVAL_SECONDS,
                "configured_sources": len(SOURCES)
            })
        )

    finally:

        client.close()


def initial_due():

    client = redis_client()

    try:

        raw = client.get(
            PREFIX + "status"
        )

        if not raw:
            return time.time()

        status = json.loads(raw)

        if not status:
            return time.time()

        timestamps = [
            datetime.fromisoformat(
                item["observed_at"]
            ).timestamp()
            for item in status
            if item.get("observed_at")
        ]

        if not timestamps:
            return time.time()

        successful = any(
            item["status"] == "SUCCESS"
            for item in status
        )

        interval = (
            INTERVAL_SECONDS
            if successful
            else RETRY_SECONDS
        )

        latest = min(
            max(timestamps),
            time.time()
        )

        return latest + interval

    finally:

        client.close()


def main():

    assert get_settings().real_staging, (
        "Career scheduler requires isolated staging"
    )

    next_run = initial_due()

    log(
        "SCHEDULER_STARTED",
        interval_seconds=INTERVAL_SECONDS,
        configured_sources=len(SOURCES)
    )

    while True:

        try:

            current = time.time()

            if current < next_run:

                heartbeat(
                    "IDLE",
                    next_run
                )

                time.sleep(
                    min(
                        TICK_SECONDS,
                        max(1, next_run-current)
                    )
                )

                continue

            heartbeat("COLLECTING")

            log("COLLECTION_STARTED")

            result = refresh()

            status = result.get("status")

            if status == "AVAILABLE":
                try:
                    from .career_market import refresh_skill_sample

                    skill_result = refresh_skill_sample()

                    log("SKILL_RESEARCH_COMPLETE", **skill_result)

                except Exception as skill_error:
                    log(
                        "SKILL_RESEARCH_ERROR",
                        error_type=type(skill_error).__name__
                    )

            if status == "AVAILABLE":

                try:
                    from .career_roadmap import refresh_roadmap

                    ai_result = refresh_roadmap()

                    log("CAREER_AI_COMPLETE", **ai_result)

                except Exception as ai_error:
                    log(
                        "CAREER_AI_ERROR",
                        error_type=type(ai_error).__name__
                    )

                next_run = (
                    time.time()
                    + INTERVAL_SECONDS
                )

                log(
                    "COLLECTION_COMPLETE",
                    successful_sources=result.get(
                        "successful_sources", 0
                    ),
                    failed_sources=result.get(
                        "failed_sources", 0
                    ),
                    items_collected=result.get(
                        "items_collected", 0
                    )
                )

                heartbeat(
                    "IDLE", next_run
                )

            else:

                next_run = (
                    time.time()
                    + RETRY_SECONDS
                )

                log(
                    "COLLECTION_RETRY_REQUIRED",
                    status=status
                )

                heartbeat(
                    "DEGRADED", next_run
                )

        except Exception as exc:

            next_run = (
                time.time()
                + RETRY_SECONDS
            )

            log(
                "SCHEDULER_ERROR",
                error_type=type(exc).__name__
            )

            try:

                heartbeat(
                    "DEGRADED", next_run
                )

            except Exception:
                pass

            time.sleep(TICK_SECONDS)


if __name__ == "__main__":

    main()
