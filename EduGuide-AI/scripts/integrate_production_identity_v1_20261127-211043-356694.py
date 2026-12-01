import sys
import csv
import json
import gzip
import hashlib
import shutil
import unicodedata

from decimal import Decimal
from pathlib import Path
from collections import Counter

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])

PREVIOUS = (
    ROOT / "data/verification"
    / "production-source-preparation-v1-20261127-210704-008780"
)

MANIFEST = PREVIOUS / "source-review-manifest.json"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def load(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )

def save(path, value):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, ensure_ascii=True)

previous = load(PREVIOUS / "summary.json")
manifest = load(MANIFEST)

assert previous["source_preparation"] == "PASS"
assert previous["frontend_build"] == "PASS"

assert sha(MANIFEST) == (
    "3af2c46021ede445d1dd5a36821b198e4413b0d517b3565f2a351b885f5eae2a"
)

assert manifest["candidate_records"] == 261778
assert len(manifest["datasets"]) == 44
assert manifest["approved_records"] == 0
assert manifest["publication_authorized"] is False

# ==========================================
# 1. Internal programme identity utility
# ==========================================

IDENTITY_SOURCE = r'''
"""Year-specific programme identities.

Internal identifiers are not official course codes.
They do not establish cross-year programme equivalence.
"""

import hashlib
import json
import unicodedata


def clean_label(value):
    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).split()
    )


def internal_programme_identity(
    exam, year, college_code, college, branch, source_code=None
):
    exam = str(exam).strip().upper()
    college_code = str(college_code).strip().upper()

    college = clean_label(college)
    branch = clean_label(branch)

    source_code = (
        str(source_code or "").strip().upper() or None
    )

    if exam not in {"KCET", "COMEDK"}:
        raise ValueError("Unsupported examination")

    if not college_code or not college or not branch:
        raise ValueError("Incomplete programme identity")

    if not 2020 <= int(year) <= 2100:
        raise ValueError("Invalid admission year")

    key = [
        exam,
        int(year),
        college_code,
        college,
        branch,
        source_code
    ]

    digest = hashlib.sha256(
        json.dumps(
            key,
            ensure_ascii=False,
            separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()

    return {
        "internal_programme_id": digest,
        "exam": exam,
        "year": int(year),
        "college_code": college_code,
        "college": college,
        "branch": branch,
        "source_branch_code": source_code,
        "official_course_code": None,
        "official_identity_approved": False,
        "cross_year_equivalence_approved": False
    }
'''

namespace = {}

exec(
    compile(IDENTITY_SOURCE, "programme_identity.py", "exec"),
    namespace
)

identity = namespace["internal_programme_identity"]

# ==========================================
# 2. Build candidate-only identity registry
# ==========================================

print("\n========== PROGRAMME IDENTITY REGISTRY ==========")

registry = {}
counts = Counter()
inputs = {}

ambiguous_rows = []

reference_path = OUT / "candidate-programme-references.jsonl.gz"

with gzip.open(
    reference_path, "wt", encoding="utf-8"
) as references:

    for dataset in manifest["datasets"]:

        assert dataset["production_approved"] is False
        assert dataset["source_approved"] is False

        csv_path = (ROOT / dataset["csv_path"]).resolve()

        assert csv_path.is_relative_to(
            (ROOT / "data").resolve()
        )

        digest = sha(csv_path)

        assert digest == dataset["csv_sha256"]

        inputs[csv_path] = digest

        observed = 0
        missing = 0
        seen = set()

        with csv_path.open(
            encoding="utf-8-sig", newline=""
        ) as handle:

            for index, raw in enumerate(
                csv.DictReader(handle), 2
            ):

                observed += 1

                assert raw["exam"].strip().upper() == dataset["exam"]
                assert int(raw["year"]) == dataset["year"]

                item = identity(
                    raw["exam"],
                    raw["year"],
                    raw["college_code"],
                    raw["college"],
                    raw["branch"],
                    raw.get("branch_code")
                )

                pid = item["internal_programme_id"]

                if pid in registry:

                    assert registry[pid]["identity"] == item

                else:

                    registry[pid] = {
                        "identity": item,
                        "records": 0,
                        "source_slots": set(),
                        "production_approved": False
                    }

                category = raw["category"].strip().upper()

                logical_key = (pid, category)

                if logical_key in seen:

                    ambiguous_rows.append({
                        "slot": dataset["slot"],
                        "csv_record_number": index,
                        "internal_programme_id": pid,
                        "category": category
                    })

                seen.add(logical_key)

                registry[pid]["records"] += 1
                registry[pid]["source_slots"].add(
                    dataset["slot"]
                )

                if item["source_branch_code"] is None:
                    missing += 1

                rank = Decimal(raw["closing_rank"])

                assert rank.is_finite()
                assert Decimal(1) <= rank <= Decimal(5000000)

                if dataset["exam"] == "COMEDK":
                    assert rank % 1 == 0

                reference = {
                    "internal_programme_id": pid,
                    "slot": dataset["slot"],
                    "quota": dataset["quota"],
                    "round": dataset["round"],
                    "category": category,
                    "closing_rank": format(rank, "f"),
                    "csv_sha256": digest,
                    "csv_record_number": index,
                    "source_page": raw.get("source_page"),
                    "table_index": raw.get("table_index"),
                    "scope": raw.get("scope"),
                    "production_approved": False
                }

                references.write(
                    json.dumps(reference) + "\n"
                )

        assert observed == dataset["expected_records"]

        assert missing == (
            dataset["missing_branch_code_records"]
        )

        counts["records"] += observed
        counts["missing_source_codes"] += missing
        counts["datasets"] += 1
        counts[dataset["exam"]] += observed

        print(
            "IDENTITY_SOURCE:", dataset["slot"],
            "| RECORDS:", observed,
            "| MISSING_SOURCE_CODES:", missing,
            "| CANDIDATE_ONLY",
            flush=True
        )

assert counts["records"] == 261778
assert counts["missing_source_codes"] == 101778
assert counts["datasets"] == 44

for item in registry.values():

    item["source_slots"] = sorted(
        item["source_slots"]
    )

registry_path = OUT / "programme-registry.json.gz"

with gzip.open(
    registry_path, "wt", encoding="utf-8"
) as handle:

    json.dump({
        "version": "programme-identity-v1",
        "identity_scope": "EXAM_AND_YEAR_SPECIFIC",
        "official_course_codes_inferred": False,
        "cross_year_equivalence_approved": False,
        "production_approved": False,
        "programmes": [
            registry[key] for key in sorted(registry)
        ]
    }, handle, ensure_ascii=True)

save(
    OUT / "ambiguous-identity-review.json",
    ambiguous_rows
)

assert sum(
    item["records"] for item in registry.values()
) == counts["records"]

assert all(
    sha(path) == digest
    for path, digest in inputs.items()
)

registry_summary = {
    **dict(counts),
    "internal_programmes": len(registry),
    "ambiguous_reference_rows": len(ambiguous_rows),
    "registry_sha256": sha(registry_path),
    "references_sha256": sha(reference_path),
    "official_codes_inferred": 0,
    "approved_records": 0,
    "original_csvs_unchanged": True,
    "publication": "NONE"
}

save(
    OUT / "identity-registry-summary.json",
    registry_summary
)

print("INTERNAL_PROGRAMMES:", len(registry))
print("CANDIDATE_REFERENCES:", counts["records"])
print("AMBIGUOUS_REFERENCE_ROWS:", len(ambiguous_rows))
print("OFFICIAL_CODES_INFERRED: 0")
print("IDENTITY_REGISTRY: PASS")

# ==========================================
# 3. Actual production release safeguards
# ==========================================

POLICY_SOURCE = r'''
"""Temporary fail-closed production admission release policy.

A reviewed database status alone does not establish that the
current evidence inventory has been approved for paid use.

Do not enable production release until a reviewed,
checksum-bound source authorization workflow is integrated.
"""

from fastapi import HTTPException

PRODUCTION_RELEASE_READY = False

RELEASE_BLOCK_REASON = (
    "Production admission guidance is not released. "
    "Approved source coverage and release authorization "
    "are required before publication or payment."
)


def production_release_blocked(settings):
    return not settings.demo and not PRODUCTION_RELEASE_READY


def require_production_release(settings):
    if production_release_blocked(settings):
        raise HTTPException(
            status_code=409,
            detail=RELEASE_BLOCK_REASON
        )


def unavailable_result():

    return {
        "version": "historical-verified-v3-release-hold",
        "is_demo": False,
        "source_years": [],
        "recommendations": [],
        "coverage_status": "PRODUCTION_RELEASE_BLOCKED",
        "notice": RELEASE_BLOCK_REASON,
        "methodology": (
            "Unapproved candidate records and experimental "
            "forecasts are excluded from paid recommendations."
        ),
        "admission_probability": None
    }
'''

changes = {}
originals = {}

def create(relative, content):

    path = ROOT / relative

    assert not path.exists(), relative

    changes[relative] = content

def replace(relative, old, new):

    if relative not in originals:

        originals[relative] = (
            ROOT / relative
        ).read_bytes()

    source = changes.get(
        relative,
        originals[relative].decode("utf-8-sig")
    ).replace("\r\n", "\n")

    assert source.count(old) == 1, (
        relative, old, source.count(old)
    )

    changes[relative] = source.replace(old, new)

create(
    "backend/app/core/programme_identity.py",
    IDENTITY_SOURCE
)

create(
    "backend/app/core/production_release.py",
    POLICY_SOURCE
)

# Block publication in production.

admissions = "backend/app/features/admissions/routes.py"

replace(
    admissions,
    "from app.integrations.r2 import store",
    "from app.integrations.r2 import store\n"
    "from app.core.production_release import require_production_release"
)

replace(
    admissions,
    """def publish(source_id:str,db:Session=Depends(get_db),user:User=Depends(super_admin)):
    src=db.scalar""",
    """def publish(source_id:str,db:Session=Depends(get_db),user:User=Depends(super_admin)):
    require_production_release(settings)
    src=db.scalar"""
)

# Block real orders before payment provider calls.

payments = "backend/app/features/payments/routes.py"

replace(
    payments,
    "from app.features.legal.routes import assert_checkout_consent",
    "from app.features.legal.routes import assert_checkout_consent\n"
    "from app.core.production_release import require_production_release"
)

replace(
    payments,
    "    assert_checkout_consent(db,p,user)",
    "    require_production_release(settings)\n"
    "    assert_checkout_consent(db,p,user)"
)

# Prevent candidate or previously marked published records
# from bypassing the production release hold.

service = "backend/app/features/predictions/service.py"

replace(
    service,
    "from app.features.career.service import branch_relevance",
    "from app.features.career.service import branch_relevance\n"
    "from app.core.production_release import (\n"
    "    production_release_blocked, unavailable_result\n"
    ")"
)

replace(
    service,
    """def has_verified_coverage(db:Session, exam:str, category:str)->bool:
    return db.scalar""",
    """def has_verified_coverage(db:Session, exam:str, category:str)->bool:
    if production_release_blocked(settings):
        return False
    return db.scalar"""
)

replace(
    service,
    '    """Only versioned and independently reviewed datasets qualify as verified."""',
    '    """Only versioned and independently reviewed datasets qualify as verified."""\n'
    "    if production_release_blocked(settings):\n"
    "        return unavailable_result()"
)

# ==========================================
# 4. Isolated production guard tests
# ==========================================

TEST_SOURCE = r'''
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import current_user

from app.core.programme_identity import internal_programme_identity
from app.core.production_release import (
    PRODUCTION_RELEASE_READY,
    production_release_blocked
)

from app.features.predictions.service import (
    has_verified_coverage,
    generate_result
)

from app.features.payments import routes as payments

from app.main import app

settings = get_settings()

assert settings.environment == "production"
assert PRODUCTION_RELEASE_READY is False
assert production_release_blocked(settings)

# Programme identities cannot imply official equivalence.

base = {
    "exam": "KCET",
    "year": 2026,
    "college_code": "TEST_ONLY",
    "college": "Synthetic institution",
    "branch": "Computer Science"
}

first = internal_programme_identity(**base)

same = internal_programme_identity(**base)

assert first == same
assert len(first["internal_programme_id"]) == 64

assert first["official_course_code"] is None
assert first["source_branch_code"] is None
assert first["official_identity_approved"] is False

different_year = internal_programme_identity(
    **{**base, "year": 2025}
)

different_branch = internal_programme_identity(
    **{**base, "branch": "Electronics Engineering"}
)

different_code = internal_programme_identity(
    **base, source_code="TEST_BRANCH"
)

assert len({
    item["internal_programme_id"]
    for item in (
        first,
        different_year,
        different_branch,
        different_code
    )
}) == 4

assert different_code["official_course_code"] is None

print("PROGRAMME_IDENTITY_TESTS: PASS")

# Fail if a production hold unexpectedly accesses a database.

class GuardDatabase:

    def __init__(self):
        self.calls = []

    def get(self, model, key):

        self.calls.append(("get", key))

        assert key == "test-prediction"

        return SimpleNamespace(
            id=key,
            user_id="student-test",
            exam="KCET",
            category="GM",
            status="awaiting_payment"
        )

    def __getattr__(self, name):
        raise AssertionError(
            "Unexpected database access: " + name
        )


db = GuardDatabase()

assert not has_verified_coverage(db, "KCET", "GM")

result = generate_result(
    db,
    SimpleNamespace(
        exam="KCET",
        rank=1000,
        category="GM"
    )
)

assert result["recommendations"] == []
assert result["is_demo"] is False

assert result["coverage_status"] == (
    "PRODUCTION_RELEASE_BLOCKED"
)

assert db.calls == []

print("PRODUCTION_RECOMMENDATION_GUARD: PASS")

def unexpected_gateway(*args, **kwargs):
    raise AssertionError(
        "Cashfree must not be called during release hold"
    )

payments.cashfree.create_order = unexpected_gateway

app.dependency_overrides[get_db] = lambda: db

app.dependency_overrides[current_user] = (
    lambda: SimpleNamespace(
        id="student-test",
        role="student"
    )
)

# No lifespan: no startup bootstrap.
client = TestClient(app)

response = client.post(
    "/api/v1/payments/create-order",
    json={
        "prediction_id": "test-prediction",
        "phone": "9999999999"
    }
)

assert response.status_code == 409, response.text

assert "not released" in response.json()["detail"]

assert db.calls == [
    ("get", "test-prediction")
]

print("REAL_PAYMENT_CREATION_BLOCKED: PASS")

response = client.post(
    "/api/v1/admin/data/imports/test-source/publish"
)

assert response.status_code == 403, response.text

print("STUDENT_PUBLICATION_DENIED: PASS")

app.dependency_overrides[current_user] = (
    lambda: SimpleNamespace(
        id="admin-test",
        role="super_admin"
    )
)

response = client.post(
    "/api/v1/admin/data/imports/test-source/publish"
)

assert response.status_code == 409, response.text

assert "not released" in response.json()["detail"]

print("PRODUCTION_ADMIN_PUBLICATION_BLOCKED: PASS")

assert db.calls == [
    ("get", "test-prediction")
]

app.dependency_overrides.clear()

assert not production_release_blocked(
    SimpleNamespace(demo=True)
)

print("DEMO_RELEASE_POLICY_UNCHANGED: PASS")
print("DATABASE_WRITES: NONE")
print("PAYMENT_PROVIDER_CALLS: NONE")
print("PUBLICATION: NONE")
print("PRODUCTION_RELEASE_GUARDS: PASS")
'''

create(
    "backend/tests/test_production_release_runtime.py",
    TEST_SOURCE
)

# ==========================================
# 5. Backup and apply source changes
# ==========================================

for relative, content in changes.items():

    compile(content, relative, "exec")

backup = OUT / "backups"

for relative, raw in originals.items():

    source = ROOT / relative

    assert source.read_bytes() == raw

    dest = backup / relative

    dest.parent.mkdir(
        parents=True, exist_ok=True
    )

    shutil.copy2(source, dest)

written = []

try:

    for relative, content in changes.items():

        path = ROOT / relative

        written.append(relative)

        path.write_text(content, encoding="utf-8")

except Exception:

    for relative in written:

        path = ROOT / relative

        if relative in originals:

            path.write_bytes(originals[relative])

        else:

            path.unlink(missing_ok=True)

    raise

source_manifest = {}

for relative in changes:

    source_manifest[relative] = {
        "before": (
            hashlib.sha256(
                originals[relative]
            ).hexdigest()
            if relative in originals else None
        ),
        "after": sha(ROOT / relative)
    }

    print("PATCHED:", relative)

save(
    OUT / "source-change-manifest.json",
    source_manifest
)

print("CHANGED_FILES:", len(changes))
print("BACKUPS: COMPLETE")
print("PYTHON_SYNTAX: PASS")
print("SOURCE_INTEGRATION: PASS")
print("PRODUCTION_RELEASE_ENABLED: NO")
print("LIVE_DATABASE_MIGRATION: NO")
