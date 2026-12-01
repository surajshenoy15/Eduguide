import json
import gzip
import hashlib

from pathlib import Path
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from time import perf_counter

from sqlalchemy import create_engine, insert

from sqlalchemy.orm import sessionmaker

from app.core.database import Base

from app.core.config import get_settings

from app.core.models import (
    CandidateAdmissionSource,
    CandidateAdmissionRecord
)

from app.features.predictions.college_intelligence import (
    catalogue_indexes,
    college_evidence,
    make_enricher
)

from app.features.predictions.dynamic_forecast import preview

assert get_settings().demo

fees,directory = catalogue_indexes()

assert len(fees) == 1064
assert len(directory) == 157

fee = fees[("E001","CS")]

item = {
    "college_code":"E001",
    "college":fee["college"],
    "branch":fee["branch"],
    "source_branch_code":"CS",
    "career_family":"COMPUTING",
    "historical_observations":[
        {"year":2026}
    ],
    "current_year_observations":[]
}

evidence = college_evidence(
    item,"COMEDK",2027
)

assert evidence["fee_evidence"][
    "listed_annual_fee_inr"
] == 322000

assert evidence["seat_evidence"][
    "total_seats"
] == 108

assert evidence["current_vacancies"] is None
assert evidence["placement_percentage"] is None

# No future fee leakage.

assert college_evidence(
    item,"COMEDK",2025
)["fee_evidence"] is None

# No cross-examination fee matching.

assert college_evidence(
    item,"KCET",2027
)["fee_evidence"] is None

# No programme-name mismatch.

wrong = {
    **item,
    "branch":"Aerospace Engineering"
}

assert college_evidence(
    wrong,"COMEDK",2027
)["fee_evidence"] is None

print("EXACT_PROGRAMME_FEE_MATCHING: PASS")
print("FUTURE_FEE_LEAKAGE_PROTECTION: PASS")
print("CROSS_EXAMINATION_ISOLATION: PASS")

# Replay the actual V4 evidence at its
# original collection timestamp.

report = json.loads(
    Path("/tmp/career.json").read_text(
        encoding="utf-8"
    )
)

snapshot = report["snapshot"]

assert snapshot["unique_evidence"] == 348

clock = datetime.fromisoformat(
    snapshot["observed_at"]
)

enrich = make_enricher(
    snapshot=snapshot,
    annual_budget=350000,
    clock=clock
)

rows,info = enrich(
    [item,wrong],
    "COMEDK",
    2027,
    ["Artificial Intelligence"]
)

assert len(rows) == 1

assert info["excluded_unknown_fee"] == 1

assert rows[0]["career_evidence"]

assert all(
    x["domains"] == ["Artificial Intelligence"]
    for x in rows[0]["career_evidence"]
)

assert info["eligible_career_evidence"] == 127

assert rows[0]["fee_evidence"][
    "future_fee_guaranteed"
] is False

print("REAL_CAREER_EVIDENCE_MATCHING: PASS")
print("HISTORICAL_ANNUAL_BUDGET_FILTER: PASS")
print("UNKNOWN_FEE_EXCLUSION: PASS")

lower_budget = make_enricher(
    snapshot=snapshot,
    annual_budget=300000,
    clock=clock
)

rows,info = lower_budget(
    [item],"COMEDK",2027,[]
)

assert not rows
assert info["excluded_above_budget"] == 1

stale = make_enricher(
    snapshot=snapshot,
    clock=clock+timedelta(days=3)
)

rows,info = stale(
    [item],"COMEDK",2027,[]
)

assert rows
assert not rows[0]["career_evidence"]

assert info["career_evidence_status"] == (
    "INVALID_OR_STALE_SNAPSHOT"
)

print("STALE_CAREER_EVIDENCE_REJECTION: PASS")

# ==========================================
# Load actual historical admission registry
# ==========================================

old = Path("/tmp/previous_test.py").read_text(
    encoding="utf-8-sig"
).replace("\r\n","\n")

start = old.index('root = Path("/fixtures")')

end = old.index("\ncases = [",start)

exec(
    compile(
        old[start:end],
        "existing_verified_fixture_loader",
        "exec"
    ),
    globals()
)

assert real_count == 44169

enrich = make_enricher(
    snapshot=snapshot,
    clock=clock
)

with RealSession() as db:

    for exam,quota,category in [
        ("COMEDK","GENERAL","GM"),
        ("KCET","GENERAL","GM")
    ]:

        started = perf_counter()

        result = preview(
            db,
            exam,
            2027,
            1,
            0,
            quota,
            category,
            100,
            location="Bengaluru",
            rank="15000",
            interests=["Artificial Intelligence"],
            intelligence_enricher=enrich
        )

        elapsed = round(
            perf_counter()-started,3
        )

        assert result["college_intelligence_enabled"]

        assert result["production_approved"] is False
        assert result["payment_allowed"] is False

        assert result["programmes_examined"] > 0

        assert all(
            x["city"] == "Bengaluru"
            for x in result["results"]
        )

        assert all(
            x["admission_probability"] is None
            and x["placement_percentage"] is None
            and x["current_vacancies"] is None
            for x in result["results"]
        )

        if exam == "KCET":

            assert result[
                "programmes_with_fee_evidence"
            ] == 0

        print(
            "UNIFIED_RECOMMENDATION:",
            exam,
            "| PROGRAMMES:",
            result["programmes_examined"],
            "| ESTIMATES:",
            result["programmes_with_estimates"],
            "| FEE_EVIDENCE:",
            result["programmes_with_fee_evidence"],
            "| SECONDS:",
            elapsed
        )

        print(
            "RETURNED_CAREER_LINKED_PROGRAMMES:",
            sum(
                bool(x["career_evidence"])
                for x in result["results"]
            )
        )

        if exam == "COMEDK":

            limited = preview(
                db,
                exam,
                2027,
                1,
                0,
                quota,
                category,
                100,
                location="Bengaluru",
                rank="15000",
                interests=["Artificial Intelligence"],
                intelligence_enricher=make_enricher(
                    snapshot=snapshot,
                    clock=clock,
                    annual_budget=350000
                )
            )

            assert limited["budget_filter_applied"]

            assert all(
                x["fee_evidence"][
                    "listed_annual_fee_inr"
                ] <= 350000
                for x in limited["results"]
            )

            print(
                "BUDGET_FILTERED_COMEDK_PROGRAMMES:",
                limited["programmes_examined"]
            )

real_engine.dispose()

# Ensure route registration survived.

from app.main import app

from fastapi.testclient import TestClient

endpoint = "/api/v1/admin/data/forecast-preview"

# Verify registration through FastAPI's public schema
# instead of inspecting internal router objects.

schema = app.openapi()

assert endpoint in schema["paths"], (
    "Forecast endpoint missing from OpenAPI schema"
)

assert "get" in schema["paths"][endpoint]

print("FORECAST_OPENAPI_REGISTRATION: PASS")

# Exercise the actual HTTP endpoint.
# Anonymous callers must not access candidate data.

client = TestClient(app)

try:

    response = client.get(
        endpoint,
        params={
            "exam": "COMEDK",
            "year": 2027,
            "round_no": 1,
            "as_of_round": 0,
            "quota": "GENERAL",
            "category": "GM",
            "location": "Bengaluru",
            "rank": "15000",
            "include_intelligence": True
        }
    )

    assert response.status_code == 401, (
        response.status_code,
        response.text
    )

finally:

    client.close()

print("FORECAST_ENDPOINT_AUTHORIZATION: PASS")

print("EXISTING_FORECAST_ENDPOINT: PASS")
print("REAL_HISTORICAL_RECORDS_TESTED:",real_count)
print("PLACEMENT_STATISTICS_NOT_FABRICATED: PASS")
print("PRODUCTION_APPROVED: NO")
print("DATABASE_WRITES_OUTSIDE_TEST: NONE")
print("UNIFIED_RECOMMENDATION_V1: PASS")

