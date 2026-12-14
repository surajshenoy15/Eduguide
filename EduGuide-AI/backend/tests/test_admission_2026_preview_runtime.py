
import os
import time

from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app
from app.core.security import current_staff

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

app.dependency_overrides[current_staff] = (
    lambda: SimpleNamespace(role="super_admin")
)

assert client.get(COVERAGE).status_code == 404
assert client.post(PATH, json=base).status_code == 404

print("DISABLED_BY_DEFAULT: PASS")

os.environ[preview.FLAG] = "1"

app.dependency_overrides.clear()

assert client.get(COVERAGE).status_code == 404
assert client.post(PATH, json=base).status_code == 404

app.dependency_overrides[current_staff] = (
    lambda: SimpleNamespace(role="student")
)

assert client.get(COVERAGE).status_code == 403
assert client.post(PATH, json=base).status_code == 403

print("ADMIN_DEPENDENCY_DENIAL: PASS")

app.dependency_overrides[current_staff] = (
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
