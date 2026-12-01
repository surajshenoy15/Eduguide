import csv

from pathlib import Path
from decimal import Decimal
from collections import Counter
from types import SimpleNamespace

from fastapi.testclient import TestClient

from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.config import get_settings
from app.core.security import current_user

from app.core.models import (
    User, DataImport, AdmissionSource,
    AdmissionCutoff, Payment
)

from app.main import app

settings = get_settings()

assert settings.demo
assert not settings.r2_bucket

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)

Base.metadata.create_all(engine)

Session = sessionmaker(bind=engine)

with Session() as db:

    db.add(User(
        id="pdf-admin-test",
        email="pdf-admin@example.com",
        role="super_admin"
    ))

    db.commit()


def test_db():

    with Session() as db:
        yield db


app.dependency_overrides[get_db] = test_db

client = TestClient(app)

endpoint = "/api/v1/admin/data/pdf-imports"

assert client.get(endpoint).status_code == 401

app.dependency_overrides[current_user] = lambda: SimpleNamespace(
    id="student-test",
    role="student"
)

assert client.get(endpoint).status_code == 403

assert client.post(
    endpoint,
    files={"file":("test.pdf", b"%PDF-invalid", "application/pdf")},
    data={
        "exam":"KCET",
        "year":"2026",
        "round_no":"1",
        "quota":"GENERAL"
    }
).status_code == 403

app.dependency_overrides[current_user] = lambda: SimpleNamespace(
    id="pdf-admin-test",
    role="super_admin"
)

verification = Path("/fixtures")

acquisition = verification / (
    "admission-2026-acquisition-v1-20261126-192043-934266"
) / "sources"

extraction = verification / (
    "admission-2026-extraction-v1-20261126-192223-753088"
)

cases = [
    ("COMEDK-2026-R1", "COMEDK", "GENERAL", 1191),
    ("COMEDK-2026-R2", "COMEDK", "GENERAL", 181),
    ("COMEDK-2026-R3", "COMEDK", "GENERAL", 547),
    ("COMEDK-2026-R4", "COMEDK", "GENERAL", 368),
    ("KCET-2026-R1-GENERAL", "KCET", "GENERAL", 20978),
    ("KCET-2026-R1-HK", "KCET", "HK", 5129),
    ("KCET-2026-R2-GENERAL", "KCET", "GENERAL", 16025),
    ("KCET-2026-R2-HK", "KCET", "HK", 3706)
]


def record_key(row):

    return (
        row["college_code"],
        row["college"],
        row.get("branch_code") or "",
        row["branch"],
        row["category"],
        Decimal(row["closing_rank"]),
        int(row["source_page"]),
        int(row["table_index"]),
        int(row["row_index"]),
        int(row["column_index"])
    )


for slot, exam, quota, count in cases:

    candidates = list(
        acquisition.glob(slot + "-*.pdf")
    )

    assert len(candidates) == 1, slot

    document = candidates[0]

    body = {
        "exam": exam,
        "year": "2026",
        "round_no": slot.split("-")[2][1:],
        "quota": quota
    }

    print("TESTING_ORIGINAL_PDF:", document.name, flush=True)

    response = client.post(
        endpoint,
        files={
            "file":(
                document.name,
                document.read_bytes(),
                "application/pdf"
            )
        },
        data=body
    )

    assert response.status_code == 201, response.text[:1500]

    result = response.json()

    assert result["records"] == count, result

    assert result["technical_validation"] == "PASS", result

    assert result["numeric_reconciliation"]["status"] == "PASS"

    independent = result["independent_cell_verification"]

    assert independent["status"] == "PASS", independent

    assert independent["matched_numeric_cells"] == count

    assert independent["mismatch_count"] == 0

    assert independent["checked_rank_cells"] == (
        independent["matched_numeric_cells"]
        + independent["matched_empty_cells"]
    )

    print(
        "INDEPENDENT_RANK_CELLS_CHECKED:",
        independent["checked_rank_cells"]
    )

    print("INDEPENDENT_PDFIUM_TEXT_CHECK: PASS")

    assert result["production_approved"] is False
    assert result["predictions_updated"] is False

    with (extraction / (slot+".csv")).open(
        encoding="utf-8-sig", newline=""
    ) as handle:

        expected = Counter(
            record_key(row)
            for row in csv.DictReader(handle)
        )

    with Session() as db:

        source = db.get(
            AdmissionSource, result["id"]
        )

        assert source.is_current is False

        batch = db.get(DataImport, source.import_id)

        actual = Counter(
            record_key(row)
            for row in batch.rows
        )

        assert actual == expected, (
            slot,
            len(actual - expected),
            len(expected - actual)
        )

        archived = Path("data/uploads") / batch.object_key

        assert archived.read_bytes() == document.read_bytes()

    duplicate = client.post(
        endpoint,
        files={
            "file":(
                document.name,
                document.read_bytes(),
                "application/pdf"
            )
        },
        data=body
    )

    assert duplicate.status_code == 409

    print("EXACT_HISTORICAL_RECORDS:", count)
    print("PDF_ARCHIVE: PASS")
    print("DUPLICATE_UPLOAD_REJECTION: PASS")
    print("DOCUMENT_REGRESSION: PASS", slot)

invalid = client.post(
    endpoint,
    files={
        "file":("fake.pdf", b"not a pdf", "application/pdf")
    },
    data={
        "exam":"KCET",
        "year":"2026",
        "round_no":"1",
        "quota":"GENERAL"
    }
)

assert invalid.status_code == 422

inventory = client.get(endpoint)

assert inventory.status_code == 200
assert len(inventory.json()) == 8

with Session() as db:

    assert db.scalar(
        select(func.count()).select_from(DataImport)
    ) == 8

    assert db.scalar(
        select(func.count()).select_from(AdmissionCutoff)
    ) == 0

    assert db.scalar(
        select(func.count()).select_from(Payment)
    ) == 0

print("REAL_PDF_DOCUMENTS_TESTED: 8")
print("EXACT_RECORDS_VERIFIED: 48125")
print("ADMIN_AUTHORIZATION: PASS")
print("INVALID_PDF_REJECTION: PASS")
print("PERSISTENT_IMPORT_SCHEMA: PASS")
print("NO_AUTOMATIC_PUBLICATION: PASS")
print("PAYMENT_PROVIDER_CALLS: NONE")


# Deliberately alter one extracted cell in an
# isolated temporary file, never the historical data.

import tempfile
import json

from app.features.admissions.pdf_extractor import (
    process_pdf,
    independent_cell_check
)

with tempfile.TemporaryDirectory() as folder:

    work = Path(folder)

    document = next(
        acquisition.glob("COMEDK-2026-R2-*.pdf")
    )

    process_pdf(
        document, work, "COMEDK", 2026, 2, "GENERAL"
    )

    raw = work / "COMEDK-2026-R2-raw-tables.jsonl"

    tables = [
        json.loads(line)
        for line in raw.read_text(
            encoding="utf-8"
        ).splitlines()
    ]

    altered = False

    for table in tables:

        for row in table["matrix"][1:]:

            for ci in range(3, len(row)):

                value = str(row[ci] or "").strip()

                if value.isdigit():

                    row[ci] = str(int(value)+1)

                    altered = True
                    break

            if altered:
                break

        if altered:
            break

    assert altered

    corrupted = work / "corrupted-test.jsonl"

    corrupted.write_text(
        "\n".join(
            json.dumps(table)
            for table in tables
        ),
        encoding="utf-8"
    )

    result = independent_cell_check(
        document, corrupted, "COMEDK"
    )

    assert result["status"] == "FAIL"

    assert result["mismatch_count"] >= 1

    print("INTENTIONAL_RANK_CORRUPTION_REJECTION: PASS")


print("AUTOMATIC_PDF_VERIFICATION_V2: PASS")

app.dependency_overrides.clear()
client.close()
engine.dispose()
