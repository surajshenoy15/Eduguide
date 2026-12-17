"""The round-aware forecast, and uploads joining and leaving the prediction data."""
import math

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.models import AdmissionSource, CandidateAdmissionRecord, CandidateAdmissionSource, DataImport, User
from app.features.admissions import publish as pub
from app.features.predictions import round_model as rm


def programme(base, jump3=1.2, years=(2022, 2023, 2024, 2025)):
    h = {}
    for i, y in enumerate(years):
        r1 = base * (1.05 ** i)
        h[(y, 1)], h[(y, 2)], h[(y, 3)] = r1, r1 * 1.15, r1 * 1.15 * jump3
    return h


def test_branch_spellings_link_across_years():
    from app.features.predictions.branch_normalization import canonical_branch
    a = canonical_branch("Electronics & Comm- unication Engineering")
    assert a == canonical_branch("Electronics & Communication Engineering")
    assert rm.link_key(("E005", "R V College", "Electronics & Comm- unication Engineering", None))[1] == a


def test_in_season_round_moves_the_published_round_forward():
    hs = [programme(b) for b in range(2000, 80000, 400)]
    model = {"factors": rm.pooled_factors(hs, 2026, range(1, 4)), "table": {}}
    h = programme(20000)
    h[(2026, 2)] = 40000                       # this season's Round 2 came out much later than usual
    got = rm.forecast(h, 2026, 3, "KCET", model)
    assert got["mode"] == "in" and got["estimate"] > 40000 and got["low"] < got["estimate"] < got["high"]
    before = rm.forecast({p: v for p, v in h.items() if p[0] < 2026}, 2026, 3, "KCET", model)
    assert before["mode"] == "pre" and before["estimate"] < got["estimate"]


def test_calibration_learns_a_bias_from_its_own_mistakes():
    # every year cutoffs closed 10% later than the year before: a naive forecast runs early
    hs = [{(y, 1): b * 1.1 ** (y - 2020) for y in range(2020, 2027)} for b in range(1000, 60000, 300)]
    model = rm.calibrate(hs, "KCET")
    offset = model["table"]["pre"]["1"][0]
    assert 0.05 < offset < 0.25 and model["scores"][0]["typical_error_percent"] < model["scores"][0]["before_correction_percent"]
    stored = {**model, "factors": rm._deserialise(model["factors"])}
    got = rm.forecast({(y, 1): 10000 * 1.1 ** (y - 2020) for y in range(2020, 2026)}, 2026, 1, "KCET", stored)
    assert abs(math.log(got["estimate"] / (10000 * 1.1 ** 6))) < 0.06


def _staged(db, rows, round_no=3):
    admin = db.scalar(select(User).where(User.role == "super_admin"))
    batch = DataImport(filename=f"R{round_no}.pdf", status="pdf_needs_review", rows=rows, errors=[], uploaded_by=admin.id)
    db.add(batch)
    db.flush()
    source = AdmissionSource(import_id=batch.id, upload_sha256="a" * 64, document_sha256="a" * 64, exam="KCET", year=2031,
                             round=f"Round {round_no}", quota="GENERAL", status="pdf_needs_review", is_current=False)
    db.add(source)
    db.commit()
    return source.id, admin.id


def _rows(n, rank=1000):
    return [{"exam": "KCET", "quota": "GENERAL", "college_code": f"E{i:03d}", "college": f"College {i}", "branch": "CIVIL ENGINEERING",
             "branch_code": None, "category": cat, "closing_rank": str(rank + i), "document_stage": "PROVISIONAL"}
            for i in range(n) for cat in ("GM", "2AG")]


def test_upload_joins_predictions_replaces_and_undoes(client):
    slot = "KCET-2031-R3-GENERAL"
    count = lambda db, s: db.scalar(select(func.count()).select_from(CandidateAdmissionRecord).where(CandidateAdmissionRecord.slot == s))
    with SessionLocal() as db:
        first, admin = _staged(db, _rows(50))
        assert pub.publish(db, first, admin)["records"] == 100
        assert count(db, slot) == 100 and pub.status(db, db.get(AdmissionSource, first))
        assert db.get(CandidateAdmissionSource, slot).document_stage == "PROVISIONAL"

        # a much smaller upload is not swapped in on its own
        small, _ = _staged(db, _rows(10))
        try:
            pub.publish(db, small, admin, automatic=True)
            raise AssertionError("should have refused")
        except Exception as exc:
            assert "by hand" in str(getattr(exc, "detail", exc))
        db.rollback()
        assert count(db, slot) == 100

        second, _ = _staged(db, _rows(60, rank=2000))
        result = pub.publish(db, second, admin)
        assert result["replaced"] and count(db, slot) == 120 and count(db, result["replaced"]) == 100
        assert db.get(CandidateAdmissionSource, result["replaced"]).document_stage.startswith("REPLACED")

        assert pub.unpublish(db, second, admin)["restored_previous"]
        assert count(db, slot) == 100 and pub.status(db, db.get(AdmissionSource, first))
        pub.unpublish(db, first, admin)
        assert db.get(CandidateAdmissionSource, slot) is None


def test_replaced_and_mock_lists_never_feed_forecasts():
    from app.features.predictions.dynamic_forecast import eligible_stage
    assert eligible_stage("PROVISIONAL", 2026, 2027)
    assert not eligible_stage("REPLACED PROVISIONAL", 2026, 2027) and not eligible_stage("MOCK_ALLOTMENT", 2026, 2027)
