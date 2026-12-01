import sys
import re
import csv
import json
import gzip
import hashlib
import shutil

from pathlib import Path, PureWindowsPath
from decimal import Decimal
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])

VERIFY = ROOT / "data/verification"

EXTRACT = VERIFY / (
    "admission-2026-extraction-v1-20261126-192223-753088"
)

ACQUIRE = VERIFY / (
    "admission-2026-acquisition-v1-20261126-192043-934266"
)

BACKEND = ROOT / "backend"

PRED = BACKEND / "app/features/predictions"

MODULE = PRED / "admission_2026_preview_api.py"
BUNDLE = PRED / "admission_2026_preview_data.json.gz"
MAIN = BACKEND / "app/main.py"
TEST = BACKEND / "tests/test_admission_2026_preview_runtime.py"

EXPECTED = {
    "COMEDK-2026-R1": 1191,
    "COMEDK-2026-R2": 181,
    "COMEDK-2026-R3": 547,
    "COMEDK-2026-R4": 368,
    "KCET-2026-R1-GENERAL": 20978,
    "KCET-2026-R1-HK": 5129,
    "KCET-2026-R2-GENERAL": 16025,
    "KCET-2026-R2-HK": 3706
}

GENERAL = """
1G 1K 1R 2AG 2AK 2AR 2BG 2BK 2BR
3AG 3AK 3AR 3BG 3BK 3BR
GM GMK GMP GMR NRI OPN OTH
S1G S1K S1R S2G S2K S2R
S3G S3K S3R S4G S4K S4R
STG STK STR
""".split()

HK = """
1H 1KH 1RH 2AH 2AKH 2ARH
2BH 2BKH 2BRH 3AH 3AKH 3ARH
3BH 3BKH 3BRH GMH GMKH GMPH GMRH
S1H S1KH S1RH S2H S2KH S2RH
S3H S3KH S3RH S4H S4KH S4RH
STH STKH STRH
""".split()

MISSING = [
    "KCET-2026-R3-GENERAL",
    "KCET-2026-R3-HK"
]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def save_json(path, value):
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=True),
        encoding="utf-8"
    )

def clean(value):
    return " ".join((value or "").split())

def parse_cell(raw, exam):
    value = (raw or "").strip()

    if value in ("", "-", "--", "\u2013", "\u2014"):
        return None

    if re.fullmatch(
        r"\d+\s*\.\s*\d+(?:\s+\d+)*", value
    ):
        value = re.sub(r"\s+", "", value)

    assert re.fullmatch(r"\d+(?:\.\d+)?", value), repr(value)

    rank = Decimal(value)

    assert Decimal(1) <= rank <= Decimal(5000000)
    assert rank == rank.quantize(Decimal("0.000001"))

    if exam == "COMEDK":
        assert rank == rank.to_integral_value()

    return rank

assert len(GENERAL) == 37
assert len(HK) == 34

summary = read_json(EXTRACT / "summary.json")
manifest = read_json(EXTRACT / "source-manifest.json")

reports = {
    item["slot"]: item
    for item in summary["results"]
}

assert set(reports) == set(EXPECTED)
assert summary["candidate_records"] == 48125
assert summary["review_issues"] == 0
assert summary["duplicate_keys"] == 0
assert summary["production_approved"] is False

assert set(summary["unresolved_sources"]) == set(MISSING)

def reconcile(slot):

    report = reports[slot]
    source = manifest[slot]

    exam = slot.split("-")[0]
    round_no = int(slot.split("-")[2][1:])

    quota = (
        "HK" if slot.endswith("-HK") else "GENERAL"
    )

    allowed = set(
        ["GM", "KKR"] if exam == "COMEDK"
        else HK if quota == "HK"
        else GENERAL
    )

    expected_stage = (
        "POST_ROUND_ALLOTMENT"
        if exam == "COMEDK"
        else "PROVISIONAL"
        if round_no == 2
        else "ALLOTMENT_FINALITY_REVIEW"
    )

    assert source["document_stage"] == expected_stage

    csv_path = EXTRACT / (slot + ".csv")
    raw_path = EXTRACT / (slot + "-raw-tables.jsonl")

    pdf_path = (
        ACQUIRE / "sources"
        / PureWindowsPath(source["path"]).name
    )

    review = read_json(
        EXTRACT / (slot + "-review.json")
    )

    assert not review["issues"]
    assert not review["duplicates"]

    assert sha(pdf_path) == source["sha256"]
    assert sha(pdf_path) == report["source_sha256"]
    assert sha(csv_path) == report["csv_sha256"]
    assert sha(raw_path) == report["raw_tables_sha256"]

    assert source["publication_approved"] is False
    assert report["production_approved"] is False

    expected_cells = {}

    # Stored row_index is one-based.
    # Stored column_index is zero-based.

    with raw_path.open(encoding="utf-8") as handle:

        for line in handle:

            table = json.loads(line)
            matrix = table["matrix"]

            assert matrix

            header = matrix[0]

            if exam == "COMEDK":

                assert [
                    clean(x).replace(" ", "").casefold()
                    for x in header[:3]
                ] == [
                    "collegecode",
                    "collegename",
                    "seatcategory"
                ]

                start = 3

            else:

                assert clean(header[0]).casefold() == "course name"
                assert set(map(clean, header[1:])) == allowed

                start = 1

            for rn, cells in enumerate(matrix[1:], 2):

                assert len(cells) == len(header)

                for col in range(start, len(cells)):

                    raw = cells[col]
                    rank = parse_cell(raw, exam)

                    if rank is None:
                        continue

                    category = clean(
                        cells[2] if exam == "COMEDK"
                        else header[col]
                    )

                    assert category in allowed

                    position = (
                        table["page"],
                        table["table"],
                        rn,
                        col
                    )

                    assert position not in expected_cells

                    raw_course = (
                        header[col] if exam == "COMEDK"
                        else cells[0]
                    )

                    expected_cells[position] = (
                        raw,
                        rank,
                        category,
                        raw_course,
                        cells[:2] if exam == "COMEDK" else None
                    )

    rows = []
    logical_keys = set()
    counts = Counter()

    with csv_path.open(
        encoding="utf-8-sig", newline=""
    ) as handle:

        for row in csv.DictReader(handle):

            position = tuple(
                int(row[field])
                for field in (
                    "source_page",
                    "table_index",
                    "row_index",
                    "column_index"
                )
            )

            assert position in expected_cells, (slot, position)

            raw, rank, category, raw_course, identity = (
                expected_cells.pop(position)
            )

            assert row["raw_rank"] == raw
            assert Decimal(row["closing_rank"]) == rank
            assert row["category"] == category
            assert row["raw_course"] == raw_course

            assert row["exam"] == exam
            assert int(row["year"]) == 2026
            assert int(row["round"]) == round_no
            assert row["quota"] == quota

            assert row["document_stage"] == expected_stage
            assert row["source_sha256"] == source["sha256"]
            assert row["production_approved"] == "False"

            if exam == "COMEDK":

                assert row["college_code"] == clean(identity[0])
                assert row["college"] == clean(identity[1])

                label = re.fullmatch(
                    r"([A-Z][A-Z0-9]{1,9})\s*[-\u2013]\s*(.+)",
                    clean(raw_course)
                )

                assert label
                assert row["branch_code"] == label.group(1)
                assert row["branch"] == label.group(2)

            else:

                assert not row["branch_code"]
                assert row["branch"] == clean(raw_course)

            branch_identity = (
                row["branch_code"]
                or re.sub(r"\s+", "", row["branch"]).casefold()
            )

            key = (
                row["college_code"],
                branch_identity,
                category
            )

            assert key not in logical_keys
            logical_keys.add(key)

            programme_id = hashlib.sha256(
                json.dumps([
                    exam,
                    2026,
                    row["college_code"],
                    branch_identity
                ]).encode()
            ).hexdigest()[:24]

            rows.append({
                "exam": exam,
                "observed_year": 2026,
                "round": round_no,
                "quota": quota,
                "programme_id": programme_id,
                "college_code": row["college_code"],
                "college": row["college"],
                "branch_code": row["branch_code"] or None,
                "branch": row["branch"],
                "category": category,
                "closing_rank": format(rank, "f"),
                "document_stage": expected_stage,
                "source_slot": slot,
                "source_page": position[0],
                "table_index": position[1],
                "row_index": position[2],
                "column_index": position[3],
                "production_approved": False
            })

            counts[category] += 1

    assert not expected_cells, (slot, len(expected_cells))

    assert len(rows) == EXPECTED[slot]
    assert len(rows) == report["records"]

    evidence = {
        "slot": slot,
        "exam": exam,
        "round": round_no,
        "quota": quota,
        "records": len(rows),
        "document_stage": expected_stage,
        "category_counts": dict(counts),
        "allowed_categories": sorted(allowed),
        "source_url": source["final_url"],
        "source_sha256": source["sha256"],
        "csv_sha256": report["csv_sha256"],
        "raw_tables_sha256": report["raw_tables_sha256"],
        "production_approved": False
    }

    print(
        "RECONCILED:", slot,
        "| RECORDS:", len(rows),
        "| CHECKSUMS: PASS",
        flush=True
    )

    return evidence, rows

print("PARALLEL_WORKERS: 3")

with ThreadPoolExecutor(max_workers=3) as pool:

    results = list(pool.map(
        reconcile, sorted(EXPECTED)
    ))

sources = {
    evidence["slot"]: evidence
    for evidence, _ in results
}

records = [
    row
    for _, rows in results
    for row in rows
]

assert len(records) == 48125

assert sum(
    Decimal(row["closing_rank"]) % 1 != 0
    for row in records
) == 808

payload = {
    "version": "admission-2026-preview-data-v1",
    "observed_year": 2026,
    "sources": sources,
    "missing_sources": MISSING,
    "records": records,
    "production_approved": False
}

bundle_bytes = gzip.compress(
    json.dumps(
        payload,
        ensure_ascii=True,
        separators=(",", ":")
    ).encode("utf-8"),
    compresslevel=9,
    mtime=0
)

bundle_hash = hashlib.sha256(bundle_bytes).hexdigest()

MODULE_SOURCE = r'''
import os
import re
import json
import gzip
import hashlib

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import (
    BaseModel, Field, StrictStr, StrictInt, StrictBool
)

from app.core.security import admin_user

router = APIRouter(
    prefix="/admin/admissions/2026",
    tags=["Admin 2026 historical preview"]
)

VERSION = "admission-2026-preview-v1"

BUNDLE_SHA256 = "__BUNDLE_HASH__"

FLAG = "EDUGUIDE_ENABLE_2026_HISTORICAL_PREVIEW"

GENERAL = set(__GENERAL__)
HK = set(__HK__)

class PreviewRequest(BaseModel):

    exam: Literal["KCET", "COMEDK"]

    rank: StrictStr = Field(
        min_length=1, max_length=32
    )

    quota: Literal["GENERAL", "HK"] = "GENERAL"

    category: StrictStr = Field(
        min_length=1, max_length=12
    )

    round_no: StrictInt = Field(ge=1, le=4)

    branch_search: StrictStr | None = Field(
        default=None, max_length=100
    )

    limit: StrictInt = Field(default=40, ge=1, le=100)

    acknowledge_unconfirmed_source: StrictBool = False

def require_enabled():

    if os.getenv(FLAG) != "1":

        raise HTTPException(
            404, "2026 historical preview is disabled"
        )

def validate_rank(value, exam):

    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,6})?", value):

        raise HTTPException(
            422, "Rank must be a positive decimal string"
        )

    rank = Decimal(value)

    if not Decimal(1) <= rank <= Decimal(5000000):

        raise HTTPException(422, "Rank outside supported range")

    if exam == "COMEDK" and rank % 1:

        raise HTTPException(422, "COMEDK rank must be an integer")

    return rank

@lru_cache(maxsize=1)
def load_data():

    path = Path(__file__).with_name(
        "admission_2026_preview_data.json.gz"
    )

    raw = path.read_bytes()

    if hashlib.sha256(raw).hexdigest() != BUNDLE_SHA256:

        raise RuntimeError("2026 bundle checksum mismatch")

    data = json.loads(gzip.decompress(raw))

    if (
        data["version"] != "admission-2026-preview-data-v1"
        or data["observed_year"] != 2026
        or len(data["records"]) != 48125
        or len(data["sources"]) != 8
        or data["production_approved"] is not False
    ):

        raise RuntimeError("Invalid 2026 data bundle")

    index = {}

    for row in data["records"]:

        if row["production_approved"] is not False:

            raise RuntimeError("Invalid approval status")

        key = (
            row["source_slot"],
            row["category"]
        )

        cutoff = Decimal(row["closing_rank"])

        index.setdefault(key, []).append(
            (cutoff, row)
        )

    return data["sources"], data["missing_sources"], index

def base_response():

    return {
        "observed_year": 2026,
        "engine_version": VERSION,
        "mode": "HISTORICAL_PREVIEW_ONLY",
        "forecast": False,
        "production_approved": False,
        "admission_probability": None,
        "eligibility_confirmed": False,
        "seat_availability_confirmed": False,
        "disclaimer": (
            "Historical candidate cutoff comparison only. "
            "Admission, eligibility and seat availability "
            "are not guaranteed."
        )
    }

@router.get("/coverage")
def coverage(admin=Depends(admin_user)):

    require_enabled()

    sources, missing, _ = load_data()

    return {
        **base_response(),
        "datasets": list(sources.values()),
        "missing_sources": missing,
        "total_records": sum(
            item["records"] for item in sources.values()
        )
    }

@router.post("/historical-preview")
def historical_preview(
    request: PreviewRequest,
    admin=Depends(admin_user)
):

    require_enabled()

    rank = validate_rank(request.rank, request.exam)

    category = request.category.strip().upper()

    if request.exam == "COMEDK":

        if request.quota != "GENERAL":

            raise HTTPException(
                422, "COMEDK uses GM or KKR categories, not KCET HK quota"
            )

        allowed = {"GM", "KKR"}

        slot = f"COMEDK-2026-R{request.round_no}"

    else:

        if request.round_no > 3:

            raise HTTPException(422, "Invalid KCET round")

        allowed = (
            HK if request.quota == "HK" else GENERAL
        )

        slot = (
            f"KCET-2026-R{request.round_no}"
            f"-{request.quota}"
        )

    if category not in allowed:

        raise HTTPException(
            422, "Category is invalid for the requested examination and quota"
        )

    sources, missing, index = load_data()

    response = {
        **base_response(),
        "exam": request.exam,
        "quota": request.quota,
        "category": category,
        "round": request.round_no,
        "student_rank": format(rank, "f"),
        "source_slot": slot,
        "category_fallback": False,
        "round_fallback": False,
        "quota_fallback": False
    }

    if slot not in sources:

        return {
            **response,
            "coverage_status": "SOURCE_UNAVAILABLE",
            "total_matches": 0,
            "results": []
        }

    source = sources[slot]

    if (
        source["document_stage"] != "POST_ROUND_ALLOTMENT"
        and not request.acknowledge_unconfirmed_source
    ):

        raise HTTPException(
            409,
            detail={
                "code": "SOURCE_FINALITY_UNCONFIRMED",
                "document_stage": source["document_stage"],
                "source_slot": slot
            }
        )

    response.update({
        "document_stage": source["document_stage"],
        "source_url": source["source_url"],
        "source_sha256": source["source_sha256"],
        "source_finality_acknowledged": (
            request.acknowledge_unconfirmed_source
        )
    })

    group = index.get((slot, category), [])

    if not group:

        return {
            **response,
            "coverage_status": "CATEGORY_NO_RECORDS",
            "total_matches": 0,
            "results": []
        }

    search = (request.branch_search or "").strip().casefold()

    matches = []

    for cutoff, row in group:

        if search and search not in row["branch"].casefold():
            continue

        within = rank <= cutoff

        item = {
            **row,
            "student_rank": format(rank, "f"),
            "rank_difference": format(cutoff - rank, "f"),
            "historical_fit": (
                "WITHIN_OBSERVED_CUTOFF"
                if within else "ABOVE_OBSERVED_CUTOFF"
            ),
            "source_url": source["source_url"],
            "source_sha256": source["source_sha256"],
            "admission_probability": None,
            "eligibility_confirmed": False,
            "seat_availability_confirmed": False
        }

        matches.append((
            not within,
            abs(cutoff - rank),
            row["programme_id"],
            item
        ))

    matches.sort(key=lambda item: item[:3])

    return {
        **response,
        "coverage_status": (
            "AVAILABLE" if matches
            else "NO_BRANCH_MATCHES"
        ),
        "total_matches": len(matches),
        "within_observed_cutoff": sum(
            not item[0] for item in matches
        ),
        "results": [
            item[3] for item in matches[:request.limit]
        ]
    }
'''

MODULE_SOURCE = (
    MODULE_SOURCE
    .replace("__BUNDLE_HASH__", bundle_hash)
    .replace("__GENERAL__", repr(GENERAL))
    .replace("__HK__", repr(HK))
)

TEST_SOURCE = r'''
import os
import time

from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app
from app.core.security import current_user

from app.features.predictions import (
    admission_2026_preview_api as preview
)

PATH = "/admin/admissions/2026/historical-preview"
COVERAGE = "/admin/admissions/2026/coverage"

OLD_PATH = "/admin/admissions/historical-preview"

# Do not use TestClient as a context manager.
# This intentionally avoids application lifespan/bootstrap.

client = TestClient(app)

os.environ.pop(preview.FLAG, None)

base = {
    "exam": "COMEDK",
    "rank": "10000",
    "category": "GM",
    "round_no": 1,
    "limit": 15
}

app.dependency_overrides[current_user] = (
    lambda: SimpleNamespace(role="super_admin")
)

assert client.get(COVERAGE).status_code == 404
assert client.post(PATH, json=base).status_code == 404

print("DISABLED_BY_DEFAULT: PASS")

os.environ[preview.FLAG] = "1"

app.dependency_overrides.clear()

assert client.get(COVERAGE).status_code == 401
assert client.post(PATH, json=base).status_code == 401

app.dependency_overrides[current_user] = (
    lambda: SimpleNamespace(role="student")
)

assert client.get(COVERAGE).status_code == 403
assert client.post(PATH, json=base).status_code == 403

print("ADMIN_DEPENDENCY_DENIAL: PASS")

app.dependency_overrides[current_user] = (
    lambda: SimpleNamespace(role="super_admin")
)

preview.load_data.cache_clear()

start = time.perf_counter()
response = client.get(COVERAGE)
cold = (time.perf_counter() - start) * 1000

assert response.status_code == 200, response.text

coverage = response.json()

assert coverage["total_records"] == 48125
assert len(coverage["datasets"]) == 8

assert set(coverage["missing_sources"]) == {
    "KCET-2026-R3-GENERAL",
    "KCET-2026-R3-HK"
}

assert coverage["production_approved"] is False

print("COVERAGE_API: PASS")

cases = [
    {
        "round_no": 1,
        "branch_search": "Artificial"
    },
    {"round_no": 2, "category": "KKR"},
    {"round_no": 3},
    {"round_no": 4}
]

for round_no in (1, 2):

    for quota, category in (
        ("GENERAL", "GM"),
        ("HK", "GMH")
    ):

        cases.append({
            "exam": "KCET",
            "quota": quota,
            "category": category,
            "round_no": round_no,
            "acknowledge_unconfirmed_source": True
        })

for category in ("S1G", "S2G", "S3G", "S4R"):

    cases.append({
        "exam": "KCET",
        "category": category,
        "round_no": 1,
        "acknowledge_unconfirmed_source": True
    })

cases.append({
    "exam": "KCET",
    "category": "GM",
    "round_no": 1,
    "rank": "3571.123456",
    "acknowledge_unconfirmed_source": True
})

timings = []

for number, fields in enumerate(cases, 1):

    request = {**base, **fields}

    start = time.perf_counter()
    response = client.post(PATH, json=request)
    elapsed = (time.perf_counter() - start) * 1000

    assert response.status_code == 200, response.text

    data = response.json()

    assert data["coverage_status"] == "AVAILABLE", data
    assert data["results"]
    assert data["production_approved"] is False
    assert data["forecast"] is False
    assert data["admission_probability"] is None

    for row in data["results"]:

        assert row["category"] == request["category"]
        assert row["round"] == request["round_no"]
        assert row["exam"] == request["exam"]
        assert row["quota"] == request.get("quota", "GENERAL")

        assert row["production_approved"] is False
        assert row["source_url"].startswith("https://")
        assert len(row["source_sha256"]) == 64

        assert Decimal(row["rank_difference"]) == (
            Decimal(row["closing_rank"])
            - Decimal(request["rank"])
        )

        if request.get("branch_search"):

            assert request["branch_search"].casefold() in (
                row["branch"].casefold()
            )

    timings.append(elapsed)

    print(
        "HTTP_CASE:", number,
        "|", request["exam"],
        "| R", request["round_no"],
        "|", request["category"],
        "| MS:", round(elapsed, 3),
        "| PASS"
    )

invalid_cases = [
    {"rank": "0"},
    {"rank": "1e3"},
    {"rank": 10000},
    {"rank": "10000.5"},
    {"category": "SCG"},
    {"quota": "HK"},
    {
        "exam": "KCET",
        "round_no": 4
    },
    {"round_no": 0},
    {"limit": 101}
]

for fields in invalid_cases:

    response = client.post(
        PATH, json={**base, **fields}
    )

    assert response.status_code == 422, response.text

assert client.post(
    PATH,
    json={
        **base,
        "exam": "KCET",
        "round_no": 1
    }
).status_code == 409

assert client.post(
    PATH,
    json={
        **base,
        "exam": "KCET",
        "round_no": 2
    }
).status_code == 409

print("SOURCE_FINALITY_GUARD: PASS")

for quota, category in (
    ("GENERAL", "GM"),
    ("HK", "GMH")
):

    response = client.post(
        PATH,
        json={
            **base,
            "exam": "KCET",
            "quota": quota,
            "category": category,
            "round_no": 3,
            "acknowledge_unconfirmed_source": True
        }
    )

    assert response.status_code == 200

    assert response.json()["coverage_status"] == (
        "SOURCE_UNAVAILABLE"
    )

    assert response.json()["results"] == []

response = client.post(
    PATH,
    json={
        **base,
        "round_no": 2,
        "category": "GM"
    }
)

assert response.status_code == 200
assert response.json()["coverage_status"] == "CATEGORY_NO_RECORDS"
assert response.json()["results"] == []

response = client.post(
    PATH,
    json={
        **base,
        "exam": "KCET",
        "category": "SCG",
        "acknowledge_unconfirmed_source": True
    }
)

assert response.status_code == 422

print("MISSING_COVERAGE_FALLBACK_PREVENTION: PASS")

os.environ["EDUGUIDE_ENABLE_HISTORICAL_PREVIEW"] = "1"

response = client.post(
    OLD_PATH,
    json={
        "exam": "COMEDK",
        "rank": "10000",
        "category": "GM",
        "round_no": 1,
        "limit": 5
    }
)

assert response.status_code == 200, response.text
assert response.json()["observed_year"] == 2025
assert response.json()["results"]

print("2025_API_REGRESSION: PASS")

app.dependency_overrides.clear()

print("\n========== 2026 API SUMMARY ==========")
print("DATASETS:", len(coverage["datasets"]))
print("RECONCILED_RECORDS:", coverage["total_records"])
print("HTTP_SUCCESS_CASES:", len(cases))
print("INVALID_INPUT_CASES:", len(invalid_cases))
print("COMEDK_ROUND_4: PASS")
print("KCET_HK: PASS")
print("KCET_S1_S4_CATEGORIES: PASS")
print("DECIMAL_PRECISION: PASS")
print("SOURCE_FINALITY_GUARD: PASS")
print("COLD_LOAD_MS:", round(cold, 3))
print("MAX_WARM_REQUEST_MS:", round(max(timings), 3))
print("LIVE_DATABASE_MIGRATION: NO")
print("DATABASE_WRITES_REQUESTED: NONE")
print("PUBLICATION: NONE")
print("ADMISSION_2026_API: PASS")
'''

compile(MODULE_SOURCE, str(MODULE), "exec")
compile(TEST_SOURCE, str(TEST), "exec")

main_bytes = MAIN.read_bytes()
main_text = main_bytes.decode("utf-8-sig")

assert "historical_preview_api" in main_text
assert "app.include_router(historical_preview_router)" in main_text

assert "admission_2026_preview_api" not in main_text

for path in (MODULE, BUNDLE, TEST):

    assert not path.exists(), (
        "Existing integration file requires inspection: "
        + str(path)
    )

append = """

# EDUGUIDE_ADMISSION_2026_PREVIEW_V1
from app.features.predictions.admission_2026_preview_api import (
    router as admission_2026_preview_router,
)

app.include_router(admission_2026_preview_router)
"""

compile(main_text + append, str(MAIN), "exec")

backup = OUT / "backups"
backup.mkdir()

shutil.copy2(MAIN, backup / "main.py")

old_api = PRED / "historical_preview_api.py"

before = {
    "main.py": sha(MAIN),
    "historical_preview_api.py": sha(old_api)
}

save_json(OUT / "checksums-before.json", before)

created = []

try:

    with MODULE.open("x", encoding="utf-8") as handle:
        created.append(MODULE)
        handle.write(MODULE_SOURCE)

    with BUNDLE.open("xb") as handle:
        created.append(BUNDLE)
        handle.write(bundle_bytes)

    TEST.parent.mkdir(parents=True, exist_ok=True)

    with TEST.open("x", encoding="utf-8") as handle:
        created.append(TEST)
        handle.write(TEST_SOURCE)

    MAIN.write_bytes(main_bytes + append.encode("utf-8"))

    assert sha(old_api) == before["historical_preview_api.py"]

except Exception:

    shutil.copy2(backup / "main.py", MAIN)

    for path in created:
        path.unlink(missing_ok=True)

    raise

after = {
    "main.py": sha(MAIN),
    "historical_preview_api.py": sha(old_api),
    "admission_2026_preview_api.py": sha(MODULE),
    "admission_2026_preview_data.json.gz": sha(BUNDLE),
    "test_admission_2026_preview_runtime.py": sha(TEST)
}

save_json(OUT / "checksums-after.json", after)

save_json(OUT / "integration-manifest.json", {
    "datasets": sources,
    "records": len(records),
    "missing_sources": MISSING,
    "bundle_sha256": bundle_hash,
    "bundle_bytes": len(bundle_bytes),
    "production_approved": False,
    "database_writes": 0,
    "source_integration": "PASS",
    "runtime_validation": "PENDING"
})

print("\n========== SOURCE INTEGRATION ==========")
print("DATASETS:", len(sources))
print("RECONCILED_RECORDS:", len(records))
print("FRACTIONAL_RANKS: 808")
print("SAVED_TABLE_RECONCILIATION: PASS")
print("BUNDLE_SHA256:", bundle_hash)
print("BUNDLE_BYTES:", len(bundle_bytes))
print("2025_API_SOURCE_UNCHANGED: PASS")
print("ROUTER_REGISTRATION: PASS")
print("PYTHON_SYNTAX: PASS")
print("SOURCE_INTEGRATION: PASS")
print("EVIDENCE_DIRECTORY:", OUT)
