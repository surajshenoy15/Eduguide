import sys
import ast
import re
import csv
import json
import gzip
import hashlib
import importlib.util

from pathlib import Path
from decimal import Decimal
from collections import Counter
from datetime import datetime, timezone

ROOT = Path(sys.argv[1])
VERIFY = ROOT / "data/verification"

FEATURE = ROOT / "backend/app/features/predictions"
MAIN = ROOT / "backend/app/main.py"

KCET = VERIFY / (
    "kcet-recommendation-preview-v1-20261126-191503-039629"
)

COMEDK = VERIFY / (
    "comedk-consolidated-evidence-audit-v1-20261126-173322-941926.json"
)

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

OUT = VERIFY / ("historical-api-integration-v1-" + STAMP)
OUT.mkdir()

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def save(name, data):
    (OUT / name).write_text(
        json.dumps(data, indent=2),
        encoding="utf-8"
    )

def resolve_path(value):
    path = Path(value)
    return path if path.is_absolute() else ROOT / path

locks = {}

def lock(path, expected=None):
    digest = sha(path)
    if expected is not None:
        assert digest == expected, str(path)
    locks[path] = digest

print("\n========== BUILD HISTORICAL API DATA ==========")

kcet_path = KCET / "historical-preview-2025.json"

lock(
    kcet_path,
    "a19e6307dc8b22a7c43ba3e69736a2195a784c5abcb82d12454ceccf7d2fe732"
)

lock(
    FEATURE / "kcet_historical_preview.py",
    "7e7d553fc1fa67435ffa412e66728fcac3e516598c521e1095350ee46da02ed4"
)

kcet = load(kcet_path)

assert len(kcet) == 44374
assert len({r["programme_id"] for r in kcet}) == 1578

lock(
    COMEDK,
    "de7d994ca6f0ce3ececcdd1254abf5089876adf28fd88d85e6ff2e59aa6a70e2"
)

inventory = load(COMEDK)

comedk = []
comedk_sources = []
seen = set()
used_hashes = set()

for dataset in inventory["dataset_summaries"]:

    if "2025" not in str(dataset["dataset"]):
        continue

    eligible = {}

    for candidate in dataset["csv_candidates"]:

        if (
            candidate["inventory_eligible"]
            and candidate["checksum_linked_evidence"]
        ):

            eligible.setdefault(
                candidate["sha256"], candidate
            )

    if len(eligible) != 1:

        raise RuntimeError(
            "COMEDK candidate is not unique: "
            + str(dataset["dataset"])
        )

    digest, candidate = next(iter(eligible.items()))

    assert digest not in used_hashes
    used_hashes.add(digest)

    path = resolve_path(candidate["path"])

    lock(path, digest)

    count = 0

    with path.open(
        encoding="utf-8-sig", newline=""
    ) as f:

        for row in csv.DictReader(f):

            count += 1

            assert row["exam"].strip().upper() == "COMEDK"
            assert int(row["year"]) == 2025

            college = row["college_code"].strip().upper()
            branch = row["branch_code"].strip().upper()
            category = row["category"].strip().upper()

            match = re.fullmatch(
                r"(?:round\s*|r)?([123])",
                str(row["round"]).strip(),
                re.I
            )

            assert match, row["round"]

            round_no = int(match.group(1))

            # Do not silently substitute categories.
            assert category in {"GM", "KKR"}, category

            rank = Decimal(row["closing_rank"])

            assert rank.is_finite()
            assert 1 <= rank <= 5000000
            assert rank == rank.to_integral_value()

            key = (college, branch, category, round_no)

            assert key not in seen
            seen.add(key)

            comedk.append({
                "exam": "COMEDK",
                "observed_year": 2025,
                "round": round_no,
                "category": category,
                "programme_id": (
                    "COMEDK|" + college + "|" + branch
                ),
                "college_code": college,
                "college": row["college"],
                "branch_code": branch,
                "branch": row["branch"],
                "closing_rank": str(int(rank)),
                "source_csv": path.name,
                "source_csv_sha256": digest,
                "source_record_number": count,
                "production_approved": False
            })

    assert count == candidate["records"]

    comedk_sources.append({
        "dataset": dataset["dataset"],
        "records": count,
        "sha256": digest
    })

    print(
        "COMEDK_DATASET:", dataset["dataset"],
        "| RECORDS:", count
    )

assert len(comedk_sources) == 3
assert len(comedk) == 1784

assert Counter(
    r["round"] for r in comedk
) == {1: 1102, 2: 174, 3: 508}

print("KCET_RECORDS:", len(kcet))
print("COMEDK_RECORDS:", len(comedk))

# Bundle only the historical preview data.
# The original PDFs and CSVs remain untouched.

payload = json.dumps({
    "version": "historical-preview-data-v1",
    "observed_year": 2025,
    "KCET": kcet,
    "COMEDK": comedk
}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

bundle = gzip.compress(payload, compresslevel=6, mtime=0)

bundle_hash = hashlib.sha256(bundle).hexdigest()

print("BUNDLE_BYTES:", len(bundle))
print("BUNDLE_SHA256:", bundle_hash)

# Reuse the application's existing admin authorization.
# Discover its exact import instead of inventing a new
# authentication mechanism.

career_routes = (
    ROOT / "backend/app/features/career/routes.py"
)

tree = ast.parse(
    career_routes.read_text(encoding="utf-8-sig")
)

admin_imports = []

for node in tree.body:

    if isinstance(node, ast.ImportFrom):

        for alias in node.names:

            if (alias.asname or alias.name) != "admin_user":
                continue

            module = node.module or ""

            if node.level:

                module = importlib.util.resolve_name(
                    "." * node.level + module,
                    "app.features.career"
                )

            admin_imports.append(
                "from " + module + " import "
                + alias.name + " as admin_user"
            )

assert len(set(admin_imports)) == 1, (
    "Could not identify the existing admin dependency"
)

admin_import = admin_imports[0]

print("ADMIN_DEPENDENCY:", admin_import)

MODULE = r"""
import os
import json
import gzip
import hashlib

from pathlib import Path
from functools import lru_cache
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictInt, StrictStr

from app.features.predictions import kcet_historical_preview as kcet

__ADMIN_IMPORT__

router = APIRouter(tags=["Admin historical preview"])

VERSION = "unified-historical-preview-v1"
BUNDLE_SHA256 = "__BUNDLE_SHA__"


class HistoricalRequest(BaseModel):

    exam: Literal["KCET", "COMEDK"]

    # String input preserves exact decimal values.
    rank: StrictStr = Field(min_length=1, max_length=32)

    category: StrictStr = Field(min_length=1, max_length=12)

    round_no: StrictInt = Field(ge=1, le=3)

    branch_search: Optional[str] = Field(
        default=None, max_length=100
    )

    limit: StrictInt = Field(default=40, ge=1, le=100)


@lru_cache(maxsize=1)
def load_indexes():

    path = Path(__file__).with_name(
        "historical_preview_data_v1.json.gz"
    )

    raw = path.read_bytes()

    if hashlib.sha256(raw).hexdigest() != BUNDLE_SHA256:
        raise RuntimeError("Historical bundle checksum mismatch")

    payload = json.loads(gzip.decompress(raw))

    if payload["version"] != "historical-preview-data-v1":
        raise RuntimeError("Unsupported historical bundle")

    if payload["observed_year"] != 2025:
        raise RuntimeError("Invalid historical year")

    if len(payload["KCET"]) != 44374:
        raise RuntimeError("Unexpected KCET record count")

    if len(payload["COMEDK"]) != 1784:
        raise RuntimeError("Unexpected COMEDK record count")

    kcet_index = kcet.build_index(payload["KCET"])

    comedk_index = {}
    seen = set()

    for row in payload["COMEDK"]:

        if (
            row["exam"] != "COMEDK"
            or row["observed_year"] != 2025
            or row["category"] not in {"GM", "KKR"}
            or row["round"] not in (1, 2, 3)
            or row["production_approved"] is not False
        ):
            raise RuntimeError("Invalid COMEDK preview record")

        rank = kcet.parse_rank(row["closing_rank"])

        if rank != rank.to_integral_value():
            raise RuntimeError("Non-integer COMEDK rank")

        key = (
            row["programme_id"],
            row["category"],
            row["round"]
        )

        if key in seen:
            raise RuntimeError("Duplicate COMEDK record")

        seen.add(key)

        group = (row["category"], row["round"])

        comedk_index.setdefault(group, []).append(
            (rank, row)
        )

    return kcet_index, comedk_index


def recommend_comedk(index, request):

    rank = kcet.parse_rank(request.rank)

    if rank != rank.to_integral_value():
        raise ValueError("COMEDK rank must be an integer")

    category = request.category.strip().upper()

    if category not in {"GM", "KKR"}:
        raise ValueError("Unsupported COMEDK category")

    search = (
        request.branch_search or ""
    ).strip().casefold()

    matches = []

    for cutoff, row in index.get(
        (category, request.round_no), []
    ):

        if search and search not in row["branch"].casefold():
            continue

        within = rank <= cutoff

        item = dict(row)

        item.update({
            "student_rank": format(rank, "f"),
            "historical_fit": (
                "WITHIN_OBSERVED_CUTOFF"
                if within
                else "ABOVE_OBSERVED_CUTOFF"
            ),
            "rank_difference": format(cutoff - rank, "f"),
            "admission_probability": None,
            "eligibility_confirmed": False,
            "seat_availability_confirmed": False,
            "production_approved": False
        })

        matches.append((
            not within,
            abs(rank - cutoff),
            row["programme_id"],
            item
        ))

    matches.sort(key=lambda item: item[:3])

    return {
        "observed_year": 2025,
        "category": category,
        "round": request.round_no,
        "total_matches": len(matches),
        "within_observed_cutoff": sum(
            not item[0] for item in matches
        ),
        "results": [
            item[3] for item in matches[:request.limit]
        ]
    }


@router.post("/admin/admissions/historical-preview")
def historical_preview(
    request: HistoricalRequest,
    admin=Depends(admin_user)
):

    if os.getenv(
        "EDUGUIDE_ENABLE_HISTORICAL_PREVIEW"
    ) != "1":

        raise HTTPException(
            status_code=404,
            detail="Historical preview is disabled"
        )

    try:

        kcet_index, comedk_index = load_indexes()

        if request.exam == "KCET":

            response = kcet.recommend(
                kcet_index,
                rank=request.rank,
                category=request.category,
                round_no=request.round_no,
                branch_search=request.branch_search,
                limit=request.limit
            )

        else:

            response = recommend_comedk(
                comedk_index, request
            )

    except ValueError as exc:

        raise HTTPException(
            status_code=422,
            detail=str(exc)
        ) from exc

    response.update({
        "exam": request.exam,
        "engine_version": VERSION,
        "mode": "HISTORICAL_PREVIEW_ONLY",
        "source_status": "CANDIDATE_ONLY",
        "forecast": False,
        "production_approved": False,
        "admission_probability": None,
        "disclaimer": (
            "Historical cutoff comparison only. "
            "Admission, eligibility and seat availability "
            "are not guaranteed."
        )
    })

    return response
"""

MODULE = MODULE.replace(
    "__ADMIN_IMPORT__", admin_import
).replace(
    "__BUNDLE_SHA__", bundle_hash
)

module_path = FEATURE / "historical_preview_api.py"
bundle_path = FEATURE / "historical_preview_data_v1.json.gz"

assert MAIN.is_file()
assert not module_path.exists()
assert not bundle_path.exists()

original = MAIN.read_bytes()

marker = "# EDUGUIDE_HISTORICAL_PREVIEW_V1"

assert marker.encode() not in original

addition = """

# EDUGUIDE_HISTORICAL_PREVIEW_V1
from app.features.predictions.historical_preview_api import (
    router as historical_preview_router,
)

app.include_router(historical_preview_router)
"""

updated = original + addition.encode("utf-8")

ast.parse(MODULE)
ast.parse(updated.decode("utf-8-sig"))

assert all(
    sha(path) == digest
    for path, digest in locks.items()
)

backup = OUT / "main.py.before"

backup.write_bytes(original)

with module_path.open("x", encoding="utf-8") as f:
    f.write(MODULE)

with bundle_path.open("xb") as f:
    f.write(bundle)

MAIN.write_bytes(updated)

save("source-integration.json", {
    "status": "SOURCE_INTEGRATED_RUNTIME_PENDING",
    "kcet_records": len(kcet),
    "comedk_records": len(comedk),
    "comedk_sources": comedk_sources,
    "bundle_sha256": bundle_hash,
    "module": str(module_path),
    "module_sha256": sha(module_path),
    "main_backup": str(backup),
    "main_before_sha256": sha(backup),
    "main_after_sha256": sha(MAIN),
    "source_files_unchanged": True,
    "production_approved": False,
    "database_writes": 0,
    "publication": "NONE"
})

print("\nSOURCE_INTEGRATION: PASS")
print("REPORT_DIRECTORY:", OUT)
print("API_RUNTIME_TEST: PENDING")