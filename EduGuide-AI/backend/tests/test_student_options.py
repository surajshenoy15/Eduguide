"""The Predict form needs both lists: categories and, once one is picked, branches."""
import hashlib

import pytest

from app.core.config import Settings
from app.core.database import SessionLocal
from app.core.models import CandidateAdmissionRecord, CandidateAdmissionSource
from app.features.predictions.routes import _options_cache
from app.seed_admission_data import _payload

URL = "/api/v1/predictions/simple/options"
SLOT = "TEST-KCET-2025-R1"


@pytest.fixture
def cutoffs(client):
    branches = ("COMPUTER SCIENCE AND ENGINEERING", "MECHANICAL ENGINEERING")
    with SessionLocal() as db:
        db.add(CandidateAdmissionSource(slot=SLOT, exam="KCET", year=2025, round_no=1, quota="GENERAL",
                                        csv_sha256="a" * 64, document_stage="FINAL", manifest_data={}))
        db.flush()
        for number, branch in enumerate(branches, 1):
            identity = {"exam": "KCET", "year": 2025, "college_code": "E999", "college": "Test College",
                        "branch": branch, "source_branch_code": f"T{number}"}
            db.add(CandidateAdmissionRecord(
                slot=SLOT, programme_id=hashlib.sha256(branch.encode()).hexdigest(), category="GM",
                closing_rank=10000 + number, csv_record_number=number,
                payload=_payload(identity, {"scope": None, "source_page": 3, "csv_sha256": "a" * 64})))
        db.commit()
    _options_cache.clear()
    yield
    _options_cache.clear()
    with SessionLocal() as db:
        db.query(CandidateAdmissionRecord).filter_by(slot=SLOT).delete()
        db.query(CandidateAdmissionSource).filter_by(slot=SLOT).delete()
        db.commit()


def test_categories_load_without_a_hidden_shell_variable(client, monkeypatch):
    monkeypatch.delenv("EDUGUIDE_ENABLE_UNIFIED_STUDENT_DEMO", raising=False)
    response = client.get(URL, params={"exam": "KCET"})
    assert response.status_code == 200, response.text
    categories = response.json()["categories"]
    assert categories[0] == "GM" and {"2AG", "SCG", "STG"} <= set(categories)


def test_branches_load_from_compact_records(client, cutoffs):
    branches = client.get(URL, params={"exam": "KCET", "category": "GM", "round_no": 1}).json()["branches"]
    labels = " ".join(b["label"] for b in branches)
    assert "Computer Science" in labels and "Mechanical" in labels


def test_empty_branch_list_is_not_cached(client):
    _options_cache.clear()
    params = {"exam": "KCET", "category": "GM", "round_no": 1}
    assert client.get(URL, params=params).json()["branches"] == []
    assert not _options_cache


def test_setting_switches_predictions_off():
    assert Settings(environment="demo").student_predictions_enabled
    assert not Settings(environment="demo", student_predictions_enabled=False).student_predictions_enabled
