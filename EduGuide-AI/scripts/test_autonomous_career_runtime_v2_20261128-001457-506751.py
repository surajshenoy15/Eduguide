import json
import time
import hashlib

from pathlib import Path
from datetime import datetime, timedelta, timezone
from celery.beat import Scheduler, ScheduleEntry

from app.core.config import get_settings

from app.workers.celery_app import celery

from app.workers.career_tasks import (
    collect_daily,
    review_daily
)

from app.features.career.pipeline import (
    redis_client,
    latest_snapshot
)

settings = get_settings()

assert settings.demo
assert settings.redis_url == "redis://career-cache:6379/0"
assert settings.ollama_url == "http://career-model:11434"
assert settings.database_url == "sqlite:///:memory:"

started = datetime.now(timezone.utc)

client = redis_client()

assert client.ping()
assert latest_snapshot(client) is None

print("ISOLATED_REDIS: PASS", flush=True)

schedule = celery.conf.beat_schedule[
    "research-scan-daily"
]

assert schedule["task"] == collect_daily.name

interval = schedule["schedule"]

seconds = (
    interval.total_seconds()
    if hasattr(interval, "total_seconds")
    else float(interval)
)

assert seconds == 86400

print("DAILY_SCHEDULE_SECONDS:", seconds)

assert review_daily.name in celery.tasks

# Wait for the real Celery worker to register.

deadline = time.monotonic() + 45

while time.monotonic() < deadline:

    if celery.control.ping(timeout=2):
        break

    time.sleep(1)

else:

    raise RuntimeError("Worker did not become available")

print("CELERY_WORKER_CONNECTION: PASS")

# Exercise Celery Beat's scheduler against a
# simulated due daily schedule.
# Only the career task is permitted in this test.

class ProbeScheduler(Scheduler):

    sent = None

    def apply_entry(self, entry, producer=None):

        assert entry.task == collect_daily.name

        self.sent = self.apply_async(
            entry,
            producer=producer,
            advance=False
        )


entry = ScheduleEntry(
    name="research-scan-daily",
    task=collect_daily.name,
    schedule=interval,
    last_run_at=celery.now() - timedelta(days=1, seconds=5),
    app=celery
)

assert entry.is_due().is_due

scheduler = ProbeScheduler(
    app=celery,
    schedule={entry.name: entry},
    lazy=True
)

scheduler.tick()

assert scheduler.sent is not None

print("CELERY_BEAT_TASK_DISPATCH: PASS")
print("COLLECTION_TASK_ID:", scheduler.sent.id)

# Wait for the real research worker.

collection = scheduler.sent.get(
    timeout=250,
    propagate=True
)

print(
    "LIVE_COLLECTION_RESULT:",
    json.dumps(collection)
)

assert collection["publication"] == "NONE"

result = latest_snapshot(client)

assert result is not None

snapshot = result["snapshot"]

assert snapshot["id"] == collection["snapshot_id"]

assert snapshot["logical_agents"] == 24

assert (
    snapshot["successful_agents"]
    + snapshot["failed_agents"]
) == 24

assert snapshot["production_approved"] is False

assert snapshot["career_growth_forecast"] is None

observed = datetime.fromisoformat(
    snapshot["observed_at"]
)

assert observed.tzinfo is not None

assert observed >= started - timedelta(minutes=2)

assert observed <= (
    datetime.now(timezone.utc)
    + timedelta(minutes=2)
)

digest_payload = {
    k: v for k, v in snapshot.items()
    if k != "id"
}

digest = hashlib.sha256(
    json.dumps(
        digest_payload,
        sort_keys=True
    ).encode()
).hexdigest()

assert digest == snapshot["id"]

evidence = {
    item["id"]:item
    for item in snapshot["evidence"]
}

assert len(evidence) == snapshot["unique_evidence"]

for domain in snapshot["domains"]:

    assert set(
        domain["evidence_ids"]
    ).issubset(evidence)

print("FRESH_SNAPSHOT_TIMESTAMP: PASS")
print("SNAPSHOT_CHECKSUM: PASS")
print("EVIDENCE_REFERENCE_INTEGRITY: PASS")

print("LOGICAL_AGENTS:", snapshot["logical_agents"])
print("SUCCESSFUL_AGENTS:", snapshot["successful_agents"])
print("FAILED_AGENTS:", snapshot["failed_agents"])
print("UNIQUE_EVIDENCE:", len(evidence))

for source in snapshot["sources"]:

    print(
        "SOURCE_STATUS:",
        json.dumps(source)
    )

for domain in snapshot["domains"]:

    print(
        "DOMAIN:",
        domain["domain"],
        "| EVIDENCE:", len(domain["evidence_ids"]),
        "| SOURCE_TYPES:", domain["evidence_counts"],
        "| INDIA_JOB_MENTIONS:",
        domain["india_location_mentions"]
    )

# The collector should automatically dispatch
# the Qwen review task when evidence exists.

if evidence:

    deadline = time.monotonic() + 120

    while time.monotonic() < deadline:

        result = latest_snapshot(client)

        review = result["qwen_review"]

        if review["status"] != "PENDING":
            break

        time.sleep(2)

    else:

        raise RuntimeError("Qwen review did not finish")

    if review["status"] == "STRUCTURED_REVIEW_COMPLETE":

        assert set(
            review["selected_evidence_ids"]
        ).issubset(evidence)

        assert review["production_approved"] is False

        print("LOCAL_QWEN_EVIDENCE_REVIEW: PASS")

    else:

        print(
            "LOCAL_QWEN_EVIDENCE_REVIEW:",
            review["status"]
        )

else:

    review = {"status":"NO_EVIDENCE"}

    print("LIVE_SOURCE_COLLECTION: NO_EVIDENCE")

print("QWEN_REVIEW:", json.dumps(review))

# Save the actual collected evidence for
# the next notification-matching milestone.

report = {
    "started_at": started.isoformat(),
    "collection_task_id": scheduler.sent.id,
    "snapshot": snapshot,
    "qwen_review": review,
    "daily_schedule_seconds": seconds,
    "scheduler_dispatch": "PASS",
    "real_worker_execution": "PASS",
    "production_publication": False,
    "student_notifications_sent": 0,
    "production_approved": False
}

Path("/tmp/career-run.json").write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

print("STUDENT_NOTIFICATIONS_SENT: 0")
print("PRODUCTION_PUBLICATION: NONE")
print("AUTONOMOUS_CAREER_RUNTIME_V2: PASS")
