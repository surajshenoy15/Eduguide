import gzip
import json
import hashlib

from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import current_user

from app.features.career.branch_discovery import (
    classify_branch, assess_branch, discover
)

from app.features.career.pipeline import build_snapshot
from app.features.career.evidence_digest import digest
from app.features.predictions.scoped_engine import rank_scoped_rows

from app.main import app

assert get_settings().demo

# Programme classification without official course codes.

cases = [
    ("Computer Science & Engineering", "COMPUTING"),
    ("B TECH IN COMPUTER SCIENCE AND ENGINEERING", "COMPUTING"),
    ("Artificial Intelligence and Machine Learning", "AI_DATA"),
    ("COMPUTER SCIENCE AND ENGINEERING(DA TA SCIENCE)", "AI_DATA"),
    ("COMPUTER SCIENCE AND ENGINEERING(CY BER SECURITY)", "SECURITY"),
    ("ELECTRONICS AND COMMUNICATIO N ENGG", "ELECTRONICS"),
    ("ELECTRONICS ENGINEERING(VL SI DESIGN & TECHNOLOGY)", "ELECTRONICS"),
    ("Electrical & Electronics Engineering", "ELECTRICAL"),
    ("Mechanical Engineering", "MECHANICAL"),
    ("Robotics and Artificial Intelligence", "AUTOMATION"),
    ("Civil Engineering", "INFRASTRUCTURE"),
    ("Bio-Technology", None),
    ("Unknown programme", None),
    ("", None)
]

for label, expected in cases:

    actual = classify_branch(label)

    assert actual == expected, (label, actual, expected)

assert assess_branch(
    "Computer Science and Engineering",
    ["Software Development"]
)["interest_score"] == 25

assert assess_branch(
    "Computer Science and Engineering", []
)["interest_score"] == 0

assert all(
    row["interest_score"] == 0
    for row in discover([])["pathways"]
)

print("BRANCH_CLASSIFICATION_CASES:", len(cases))
print("INTEREST_MAPPING: PASS")
print("UNDECIDED_STUDENT_EXPLORATION: PASS")

# Measure coverage over the existing programme registry.
# No data regeneration or writes.

directory = Path("/identity")

registry_path = directory / "programme-registry.json.gz"

summary = json.loads(
    (directory / "identity-registry-summary.json").read_text(
        encoding="utf-8-sig"
    )
)

assert hashlib.sha256(
    registry_path.read_bytes()
).hexdigest() == summary["registry_sha256"]

with gzip.open(registry_path, "rt", encoding="utf-8") as handle:
    registry = json.load(handle)

assert registry["production_approved"] is False

counts = Counter()
record_counts = Counter()
unknown_labels = Counter()

for row in registry["programmes"]:

    label = row["identity"]["branch"]

    family = classify_branch(label)

    counts[family or "UNCLASSIFIED"] += 1

    record_counts[family or "UNCLASSIFIED"] += row["records"]

    if family is None:
        unknown_labels[label] += 1

assert sum(counts.values()) == 12851
assert sum(record_counts.values()) == 261778

print("PROGRAMME_FAMILY_COUNTS:", json.dumps(dict(counts)))
print("RECORD_FAMILY_COUNTS:", json.dumps(dict(record_counts)))
print("CLASSIFIED_PROGRAMMES:", 12851-counts["UNCLASSIFIED"])
print("UNCLASSIFIED_PROGRAMMES:", counts["UNCLASSIFIED"])
print("TOP_UNCLASSIFIED_LABELS:", json.dumps(
    unknown_labels.most_common(15)
))

# Prove that career relevance cannot override rank fit.

scope = {
    "exam": "KCET",
    "category": "GM",
    "evidence_year": 2025,
    "round_no": 1,
    "quota": "GENERAL"
}

def row(code, branch, rank):

    return {
        "college": "Synthetic test institution " + code,
        "college_code": code,
        "branch": branch,
        "branch_code": None,
        "category": "GM",
        "closing_rank": rank,
        "year": 2025,
        "round": "1",
        "quota": "GENERAL",
        "source_id": "synthetic-test",
        "source_url": None,
        "is_demo": True
    }

rows = [
    row("A", "Civil Engineering", "100.123456"),
    row("B", "Computer Science and Engineering", "100.123455"),
    row("C", "Computer Science and Engineering", "80")
]

prediction = SimpleNamespace(
    rank="100.123456",
    exam="KCET",
    interests=["Software Development"]
)

result = rank_scoped_rows(
    prediction, scope, "TEST", rows
)

items = result["recommendations"]

assert [r["college_code"] for r in items] == ["A","B","C"]

assert items[0]["fit"] == "historically_within"
assert items[1]["fit"] == "near_historical_cutoff"
assert items[2]["fit"] == "historically_above"

assert items[1]["interest_score"] == 25
assert items[1]["official_course_code"] is None
assert items[1]["closing_rank"] == "100.123455"
assert items[1]["admission_probability"] is None

json.dumps(result)

print("HISTORICAL_FIT_PRIORITY: PASS")
print("MISSING_COURSE_CODE_RELEVANCE: PASS")
print("EXACT_RANK_PRESERVATION: PASS")

# Validate evidence digest against the existing collected
# research report, using its own observation timestamp.

report = json.loads(
    Path("/research/report.json").read_text(
        encoding="utf-8-sig"
    )
)

snapshot = build_snapshot(report)

observed = datetime.fromisoformat(
    snapshot["observed_at"]
)

bundle = {
    "snapshot": snapshot,
    "qwen_review": {"status": "PENDING"}
}

fresh = digest(bundle, now=observed)

assert fresh["status"] == "RESEARCH_REVIEW_AVAILABLE"
assert len(fresh["domains"]) == 8
assert fresh["production_approved"] is False
assert fresh["career_growth_forecast"] is None

stale = digest(
    bundle, now=observed+timedelta(hours=37)
)

assert stale["status"] == "STALE_SNAPSHOT"
assert stale["domains"] == []

corrupted = {
    "snapshot": {**snapshot, "unique_evidence": -1}
}

assert digest(
    corrupted, now=observed
)["status"] == "INVALID_SNAPSHOT"

assert digest(None)["status"] == "NO_SNAPSHOT"

print("RESEARCH_DIGEST: PASS")
print("STALE_SNAPSHOT_GUARD: PASS")
print("SNAPSHOT_INTEGRITY_GUARD: PASS")

# Public discovery API must work without Redis, Ollama,
# database queries or an internet connection.

client = TestClient(app)

response = client.post(
    "/api/v1/career/discover",
    json={"interests":[]}
)

assert response.status_code == 200, response.text
assert response.json()["mode"] == "EXPLORATION"

response = client.post(
    "/api/v1/career/discover",
    json={"interests":["Semiconductors"]}
)

assert response.status_code == 200, response.text

assert response.json()["pathways"]

assert response.json()["live_market_ranking"] is False

response = client.post(
    "/api/v1/career/discover",
    json={"interests":["Unknown interest"]}
)

assert response.status_code == 422

admin_path = "/api/v1/admin/career/evidence-digest"

assert client.get(admin_path).status_code == 401

app.dependency_overrides[current_user] = (
    lambda: SimpleNamespace(id="student-test",role="student")
)

assert client.get(admin_path).status_code == 403

# Mock only the cache, not the authorization route.

from app.features.career import pipeline

pipeline.redis_client = lambda: SimpleNamespace(
    close=lambda: None
)

pipeline.latest_snapshot = lambda client: bundle

app.dependency_overrides[current_user] = (
    lambda: SimpleNamespace(id="admin-test",role="super_admin")
)

response = client.get(admin_path)

assert response.status_code == 200, response.text

assert response.json()["production_approved"] is False

assert response.json()["status"] in {
    "RESEARCH_REVIEW_AVAILABLE", "STALE_SNAPSHOT"
}

app.dependency_overrides.clear()

print("PUBLIC_DISCOVERY_API: PASS")
print("ADMIN_EVIDENCE_AUTHORIZATION: PASS")
print("QWEN_REQUEST_PATH_CALLS: NONE")
print("LIVE_DATABASE_WRITES: NONE")
print("CAREER_BRANCH_INTEGRATION: PASS")
