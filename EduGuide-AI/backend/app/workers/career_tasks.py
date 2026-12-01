
"""Scheduled career research and independent Qwen review."""

import json

from .celery_app import celery
from app.features.career.pipeline import (
    PREFIX,
    RETENTION,
    redis_client,
    collect_snapshot,
    save_snapshot,
    read_snapshot,
    review_snapshot,
)

@celery.task(
    name="app.workers.career_tasks.collect_daily",
    soft_time_limit=200,
    time_limit=220,
)
def collect_daily():

    client = redis_client()

    lock = client.lock(
        PREFIX + "collector-lock",
        timeout=240
    )

    if not lock.acquire(blocking=False):
        return {"status": "ALREADY_RUNNING"}

    try:

        snapshot = collect_snapshot()
        save_snapshot(client, snapshot)

        sid = snapshot["id"]

        from app.features.career.notifications import feature_enabled

        if feature_enabled() and snapshot["unique_evidence"]:

            try:
                notify_daily.delay(sid)

            except Exception:

                client.set(
                    PREFIX + "notifications:" + sid,
                    json.dumps({"status": "QUEUE_FAILED"}),
                    ex=RETENTION
                )

        if snapshot["unique_evidence"]:

            try:
                review_daily.delay(sid)

            except Exception:

                client.set(
                    PREFIX + "review:" + sid,
                    json.dumps({
                        "status": "QUEUE_FAILED"
                    }),
                    ex=RETENTION
                )

        return {
            "status": snapshot["status"],
            "snapshot_id": sid,
            "unique_evidence": snapshot["unique_evidence"],
            "publication": "NONE"
        }

    finally:
        lock.release()


@celery.task(
    name="app.workers.career_tasks.review_daily",
    soft_time_limit=75,
    time_limit=90,
)
def review_daily(snapshot_id):

    client = redis_client()
    snapshot = read_snapshot(client, snapshot_id)

    if not snapshot:
        return {"status": "SNAPSHOT_MISSING"}

    result = review_snapshot(snapshot)

    client.set(
        PREFIX + "review:" + snapshot_id,
        json.dumps(result),
        ex=RETENTION
    )

    return {
        "status": result["status"],
        "snapshot_id": snapshot_id,
        "publication": "NONE"
    }


@celery.task(
    name="app.workers.career_tasks.notify_daily",
    soft_time_limit=60,
    time_limit=75
)
def notify_daily(snapshot_id):

    from app.core.database import SessionLocal

    from app.features.career.notifications import (
        feature_enabled,
        deliver_updates
    )

    if not feature_enabled():

        return {
            "status": "DISABLED",
            "created": 0
        }

    client = redis_client()

    snapshot = read_snapshot(client, snapshot_id)

    if not snapshot or snapshot.get("id") != snapshot_id:

        return {
            "status": "SNAPSHOT_MISSING",
            "created": 0
        }

    with SessionLocal() as db:

        result = deliver_updates(db, snapshot)

    client.set(
        PREFIX + "notifications:" + snapshot_id,
        json.dumps(result),
        ex=RETENTION
    )

    return result
