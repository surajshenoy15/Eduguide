import csv
import gzip
import json
import hashlib

from pathlib import Path
from decimal import Decimal
from collections import Counter
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, insert
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.core.config import get_settings

from app.core.models import (
    CandidateAdmissionSource,
    CandidateAdmissionRecord
)

from app.features.predictions.college_location import (
    resolve_college_location,
    filter_programmes
)

from app.features.predictions.scoped_engine import (
    rank_scoped_rows,
    scoped_coverage
)

from app.features.predictions.dynamic_forecast import preview

assert get_settings().demo

cases = [
    ("BMS College of Engineering, Bengaluru", "Bengaluru"),
    ("RV Test Institute, Bangalore", "Bengaluru"),
    ("Test College, Bangalore - 560004", "Bengaluru"),
    ("Test College, Mysore", "Mysuru"),
    ("Test College, Mangalore", "Mangaluru"),
    ("Test College, Hubli", "Hubballi"),
    ("Bangalore Institute, Mysuru", "Mysuru"),
    ("Test College, Bengaluru Rural", None),
    ("Test College, Bangalore Urban", None),
    ("Test College, Devanahalli, Bengaluru", None),
    ("Test College, Bidadi, Bangalore", None),
    ("Test College, Moodbidri, Mangaluru", None),
    ("Unknown Engineering College", None),
    ("Bangalore University Institute", None)
]

for label, expected in cases:

    result = resolve_college_location(label)

    assert result["city"] == expected, (
        label, result, expected
    )

    assert result["campus_address_verified"] is False

print("LOCATION_TEST_CASES:", len(cases))

print("CITY_ALIAS_HANDLING: PASS")
print("DISTRICT_AND_CITY_ISOLATION: PASS")
print("UNKNOWN_LOCATION_REJECTION: PASS")

scope = {
    "exam": "KCET",
    "category": "2AG",
    "evidence_year": 2025,
    "round_no": 2,
    "quota": "GENERAL"
}

student = SimpleNamespace(
    **scope,
    rank=Decimal("15000.5"),
    interests=["Semiconductors"],
    location="Bengaluru",
    budget="Any"
)

def row(code, college, branch, branch_code, rank):

    return {
        "college_code": code,
        "college": college,
        "branch": branch,
        "branch_code": branch_code,
        "category": "2AG",
        "closing_rank": rank,
        "year": 2025,
        "round": "2",
        "quota": "GENERAL",
        "source_id": "synthetic-test",
        "source_url": None,
        "source_sha256": None,
        "source_csv_sha256": None,
        "source_type": "SYNTHETIC TEST",
        "is_demo": True
    }

rows = [
    row(
        "T001", "Synthetic College A, Bengaluru",
        "Electronics and Communication Engineering",
        "EC", "20000.5"
    ),
    row(
        "T002", "Synthetic College B, Mysuru",
        "Electronics and Communication Engineering",
        "EC", "25000"
    ),
    row(
        "T003", "Synthetic College C",
        "Computer Science and Engineering",
        "CS", "30000"
    ),
    row(
        "T004", "Synthetic College D, Bangalore",
        "Computer Science and Engineering",
        "CS", "10000"
    )
]

result = rank_scoped_rows(
    student, scope, "DEMO_COVERAGE_AVAILABLE", rows
)

assert result["matching_programmes"] == 2

assert all(
    item["city"] == "Bengaluru"
    for item in result["recommendations"]
)

assert result["recommendations"][0][
    "college_code"
] == "T001"

assert result["recommendations"][0][
    "interest_score"
] > 0

assert Decimal(
    result["recommendations"][0]["rank_margin"]
) == Decimal("5000")

assert result["location_filter"][
    "excluded_other_location"
] == 1

assert result["location_filter"][
    "excluded_unknown_location"
] == 1

print("RANK_LOCATION_INTEREST_INTEGRATION: PASS")
print("FRACTIONAL_RANK_PRESERVATION: PASS")

with patch(
    "app.features.predictions.scoped_engine.source_rows",
    return_value=("DEMO_COVERAGE_AVAILABLE", rows)
):

    coverage = scoped_coverage(None, student)

    assert coverage["matching_programmes"] == 2

    student.location = "Belagavi"

    coverage = scoped_coverage(None, student)

    assert coverage["matching_programmes"] == 0
    assert not coverage["can_continue"]

    assert coverage["coverage_status"] == (
        "LOCATION_NO_MATCH"
    )

    student.location = "Invalid City"

    coverage = scoped_coverage(None, student)

    assert not coverage["can_continue"]

    assert coverage["coverage_status"] == "INVALID_LOCATION"

    student.location = "Any"

    coverage = scoped_coverage(None, student)

    assert coverage["matching_programmes"] == 4

print("NO_LOCATION_FALLBACK: PASS")
print("COVERAGE_PREFLIGHT_FILTERING: PASS")
print("ANY_LOCATION_BEHAVIOUR: PASS")

# ==========================================
# Load previously verified historical fixtures
# ==========================================

old = Path("/tmp/previous_test.py").read_text(
    encoding="utf-8-sig"
).replace("\r\n", "\n")

start = old.index('root = Path("/fixtures")')
end = old.index("\ncases = [", start)

loader = old[start:end]

exec(compile(
    loader,
    "existing_verified_fixture_loader",
    "exec"
), globals())

assert real_count == 44169, real_count

print("REAL_HISTORICAL_RECORDS_LOADED:", real_count)

# Measure source-label coverage over all
# programme identities.

counts = Counter()

for item in registry.values():

    info = resolve_college_location(
        item["college"]
    )

    counts[
        info["city"] or "UNRESOLVED"
    ] += 1

for city, count in sorted(counts.items()):

    print("LOCATION_CATALOGUE:", city, count)

assert sum(counts.values()) == len(registry)

assert counts["Bengaluru"] > 0

# Exercise the actual dynamic prediction service.

with RealSession() as db:

    any_location = preview(
        db,
        "KCET", 2027, 2, 0,
        "GENERAL", "GM", 200,
        location="Any",
        rank="15000",
        interests=["Semiconductors"]
    )

    bangalore = preview(
        db,
        "KCET", 2027, 2, 0,
        "GENERAL", "GM", 200,
        location="Bengaluru",
        rank="15000",
        interests=["Semiconductors"]
    )

    assert bangalore["programmes_examined"] > 0

    assert bangalore["programmes_examined"] < (
        any_location["programmes_examined"]
    )

    assert all(
        item["city"] == "Bengaluru"
        for item in bangalore["results"]
    )

    assert bangalore["production_approved"] is False
    assert bangalore["payment_allowed"] is False

    assert all(
        item["admission_probability"] is None
        for item in bangalore["results"]
    )

    print(
        "ALL_LOCATION_PROGRAMMES:",
        any_location["programmes_examined"]
    )

    print(
        "BENGALURU_FILTERED_PROGRAMMES:",
        bangalore["programmes_examined"]
    )

    print(
        "BENGALURU_EXPERIMENTAL_ESTIMATES:",
        bangalore["programmes_with_estimates"]
    )

    print("REAL_FORECAST_LOCATION_FILTER: PASS")

real_engine.dispose()

print("PRODUCTION_PUBLICATION: NONE")
print("COLLEGE_LOCATION_INTELLIGENCE_V1: PASS")
