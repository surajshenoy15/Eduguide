import sys
import os
import json
import shutil
import subprocess

from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
api, worker = sys.argv[3:5]

docker = shutil.which("docker")

assert docker, "Docker CLI unavailable"

def inspect(name):

    return json.loads(
        subprocess.check_output(
            [docker, "inspect", name],
            encoding="utf-8"
        )
    )[0]

def env_map(info):

    return dict(
        entry.split("=", 1)
        for entry in info["Config"]["Env"]
        if "=" in entry
    )

info = inspect(api)
env = env_map(info)

# ==========================================
# 1. Verify isolated existing runtime
# ==========================================

for key, expected in {
    "ENVIRONMENT": "staging",
    "ADMISSION_MODE": "real",
    "CAREER_INTELLIGENCE_MODE": "live",
    "PAYMENT_MODE": "simulation",
    "EMAIL_MODE": "simulation",
    "ALLOW_SYNTHETIC_DATA": "false",
    "CASHFREE_CLIENT_ID": "",
    "CASHFREE_CLIENT_SECRET": "",
    "BREVO_API_KEY": ""
}.items():

    assert env.get(key) == expected, key

db = urlsplit(env["DATABASE_URL"])

assert db.hostname == "eduguide-candidate-db"
assert db.path == "/candidate_admission_test"
assert db.username == "candidate_test"

assert info["State"]["Running"]

networks = list(
    info["NetworkSettings"]["Networks"]
)

bridge = [
    name for name in networks
    if name.startswith("eduguide-real-bridge-")
]

internal = [
    name for name in networks
    if name.startswith("eduguide-integration-")
]

assert len(bridge) == 1
assert len(internal) == 1
assert len(networks) == 2

print("ISOLATED_RUNTIME: PASS")

# ==========================================
# 2. Create application-side scheduler
# ==========================================

path = (
    root
    / "backend/app/features/career"
    / "opportunity_scheduler.py"
)

source = r'''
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
'''

compile(source, str(path), "exec")

raw = source.encode("utf-8")

if path.exists():

    assert path.read_bytes() == raw, (
        "Existing scheduler has different source"
    )

else:

    path.write_bytes(raw)

print("SCHEDULER_MODULE: READY")

# ==========================================
# 3. Reuse existing backend image
# ==========================================

image = info["Image"]

image_info = json.loads(
    subprocess.check_output(
        [docker, "image", "inspect", image],
        encoding="utf-8"
    )
)[0]

image_env = env_map(image_info)

overrides = {
    key: value
    for key, value in env.items()
    if image_env.get(key) != value
}

# Never print credentials.
# Docker receives environment values through its
# process environment, not plaintext CLI arguments.

for key in (
    "PATH",
    "SYSTEMROOT",
    "COMSPEC",
    "DOCKER_HOST",
    "DOCKER_CONFIG"
):

    assert key not in overrides, (
        "Unsafe environment override: " + key
    )

overrides["PYTHONDONTWRITEBYTECODE"] = "1"
overrides["PYTHONUNBUFFERED"] = "1"

child_env = os.environ.copy()
child_env.update(overrides)

app_mount = root / "backend/app"

assert (
    app_mount
    / "features/career/opportunity_engine.py"
).exists()

existing = subprocess.run(
    [docker, "inspect", worker],
    stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL
)

if existing.returncode == 0:

    old = inspect(worker)

    assert old["Config"]["Labels"].get(
        "com.eduguide.role"
    ) == "career-refresh-v51"

    assert old["Image"] == image

    old_env = env_map(old)

    assert old_env.get("DATABASE_URL") == env.get(
        "DATABASE_URL"
    )

    assert old_env.get("REDIS_URL") == env.get(
        "REDIS_URL"
    )

    assert set(
        old["NetworkSettings"]["Networks"]
    ) == set(networks)

    assert not old["HostConfig"]["PortBindings"]

    if not old["State"]["Running"]:

        subprocess.run(
            [docker, "start", worker],
            check=True
        )

    print("EXISTING_SCHEDULER_REUSED")

else:

    command = [
        docker,
        "create",
        "--name", worker,
        "--label",
        "com.eduguide.role=career-refresh-v51",
        "--restart", "unless-stopped",
        "--network", bridge[0],
        "--init",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--workdir", "/app",
        "--mount",
        "type=bind,source="
        + str(app_mount)
        + ",target=/app/app,readonly",
        "--entrypoint", "python"
    ]

    for key in sorted(overrides):

        command.extend([
            "--env", key
        ])

    command.extend([
        image,
        "-u",
        "-m",
        "app.features.career.opportunity_scheduler"
    ])

    created = False

    try:

        subprocess.run(
            command,
            env=child_env,
            check=True
        )

        created = True

        subprocess.run(
            [
                docker,
                "network",
                "connect",
                internal[0],
                worker
            ],
            check=True
        )

        subprocess.run(
            [docker, "start", worker],
            check=True
        )

    except Exception:

        if created:

            subprocess.run(
                [docker, "rm", "-f", worker],
                check=False
            )

        raise

print("CAREER_SCHEDULER_CONTAINER: RUNNING")
print("PUBLIC_PORTS_ADDED: NO")
print("NEW_LLM_INSTANCES: ZERO")
print("DATABASE_MIGRATION: NOT_REQUIRED")

summary = {
    "version": "career-refresh-v51",
    "container": worker,
    "interval_seconds": 7200,
    "retry_seconds": 900,
    "restart_policy": "unless-stopped",
    "production_approved": False
}

(out / "installation.json").write_text(
    json.dumps(summary, indent=2),
    encoding="utf-8"
)
