import time

from fastapi import APIRouter, Depends, HTTPException
from app.core.activity import log_event
from decimal import Decimal
from pydantic import BaseModel, Field, field_validator, model_validator
from app.core.admission_scope import validate_scope
from .scoped_engine import scoped_coverage
from app.core.ranks import validate_student_rank, rank_text
from typing import Literal
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.pricing import price_inr
from app.core.models import Payment, Prediction, User
from app.core.security import current_user
from .shortlist import (
    MAX_SAVED, comparison_response, programme_catalogue, saved_ids,
    shortlist_response, validate_programme_ids, view_result,
)

router = APIRouter(prefix='/predictions', tags=['Predictions'])


class DraftInput(BaseModel):
    exam: Literal['KCET', 'COMEDK']
    rank: Decimal
    category: str = Field(min_length=1, max_length=30, pattern=r'^[A-Za-z0-9-]+$')
    interests: list[str] = Field(default_factory=list, max_length=5)
    location: str = Field(default='Any', max_length=120)

    evidence_year: int | None = Field(default=None, strict=True)
    round_no: int | None = Field(default=None, strict=True)
    quota: Literal['GENERAL', 'HK'] | None = None

    @model_validator(mode='after')
    def check_scope(self):
        values = (self.evidence_year, self.round_no, self.quota)

        # Preserve compatibility for old requests and reports.
        if all(value is None for value in values):
            return self

        if any(value is None for value in values):
            raise ValueError('Reference year, round and quota are required together')

        self.category = self.category.upper()

        validate_scope(
            self.exam, self.category,
            self.evidence_year, self.round_no, self.quota
        )
        return self

    @field_validator('rank', mode='before')
    @classmethod
    def validate_rank(cls, value, info):
        return validate_student_rank(
            value, info.data.get('exam')
        )



from .branch_normalization import branch_label


class SimpleAdmissionInput(BaseModel):

    model_config = {"extra": "forbid"}

    exam: Literal["KCET", "COMEDK"]
    rank: Decimal
    category: str = Field(min_length=1, max_length=30)
    branch: str = Field(min_length=1, max_length=300)
    # Optional second choice; the report covers both.
    second_branch: str | None = Field(default=None, min_length=1, max_length=300)
    round_no: Literal[1, 2, 3]
    # Optional: "Any" or comma-separated cities, e.g. "Bengaluru, Mysuru".
    location: str = Field(default="Any", max_length=120)

    @field_validator("location")
    @classmethod
    def validate_location(cls, value):
        from .college_location import requested_cities
        cities = requested_cities(value)
        return ", ".join(cities) if cities else "Any"

    @field_validator("rank", mode="before")
    @classmethod
    def validate_rank(cls, value, info):
        return validate_student_rank(
            value, info.data.get("exam")
        )


def require_simple_demo():

    from .student_intelligence import enabled

    if not enabled():
        raise HTTPException(
            409,
            "Admission intelligence is not available for purchase yet."
        )


def simple_selection(db, body):

    from .automatic_scope import resolve_student

    require_simple_demo()

    try:
        return resolve_student(db, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get("/simple/locations")
def simple_locations():
    from .college_location import PREFERRED_CITY_OPTIONS
    return {"locations": list(PREFERRED_CITY_OPTIONS)}


def warm_up_options():
    """Load the lists most students need, so the first visitor doesn't wait for the database."""
    from app.core.database import SessionLocal
    from .student_intelligence import enabled
    if not enabled():
        return
    with SessionLocal() as db:
        for exam in ("KCET", "COMEDK"):
            for category, round_no in ((None, 1), ("GM", 1), ("GM", 2), ("GM", 3)):
                try:
                    simple_options(exam, category, round_no, db)
                except Exception:
                    return      # no data yet; the first visitor loads it instead
        # Load the cutoff lists behind the most common searches (General Merit, every round).
        for exam, rank in (("KCET", "20000"), ("COMEDK", "15000")):
            for round_no in (1, 2, 3):
                try:
                    branch = (simple_options(exam, "GM", round_no, db).get("branches") or [None])[0]
                    branch = branch.get("value") if isinstance(branch, dict) else branch
                    if branch:
                        simple_coverage(SimpleAdmissionInput(exam=exam, rank=rank, category="GM", branch=branch,
                                                             round_no=round_no, location="Any"), db)
                except Exception:
                    pass


_OPTIONS_TTL = 3600  # seconds; cutoffs change only when staff publish new ones
_options_cache: dict[tuple, tuple[float, dict]] = {}


@router.get("/simple/options")
def simple_options(
    exam: Literal["KCET", "COMEDK"],
    category: str | None = None,
    round_no: int = 1,
    db: Session = Depends(get_db)
):

    from .automatic_scope import (
        category_scopes,
        branch_catalogue,
        historical_category_codes,
        category_notice
    )

    require_simple_demo()

    try:

        if round_no not in (1, 2, 3):
            raise ValueError("Select Round 1, 2 or 3")

        # Same for every visitor and costs 1-3 s over a remote database, so share it briefly.
        cache_key = (exam, category, round_no)
        cached = _options_cache.get(cache_key)
        if cached and cached[0] > time.monotonic():
            return cached[1]

        historical = historical_category_codes(db, exam)

        categories = sorted(
            set(category_scopes(db, exam))
            | set(historical)
        )

        if "GM" in categories:
            categories.remove("GM")
            categories.insert(0, "GM")

        branches = []

        if category is not None:

            branches = [
                {
                    "value": name,
                    "label": branch_label(name),
                    "programme_count": info["programme_count"]
                }
                for name, info in sorted(
                    branch_catalogue(
                        db, exam, category, round_no
                    ).items()
                )
            ]

        result = {
            "exam": exam,
            "categories": categories,
            "historical_categories": historical,
            "rounds": [1, 2, 3],
            "selected_round": round_no,
            "category_notice": (
                category_notice(db, exam, category)
                if category else None
            ),
            "branches": branches,
            "automatic_evidence_selection": True,
            "experimental": True
        }

        # Never remember an empty list: data may be loaded a moment later.
        if branches if category else categories:
            _options_cache[cache_key] = (time.monotonic() + _OPTIONS_TTL, result)

        return result

    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post("/simple/coverage")
def simple_coverage(
    body: SimpleAdmissionInput,
    db: Session = Depends(get_db)
):

    from .student_intelligence import student_coverage

    # The same answers give the same result until new cutoffs arrive (publishing clears this).
    cache_key = ("coverage", body.model_dump_json())
    cached = _options_cache.get(cache_key)
    if cached and cached[0] > time.monotonic():
        return cached[1]

    selection = simple_selection(db, body)

    coverage = student_coverage(db, selection)

    coverage["reference_year"] = selection.evidence_year

    coverage["latest_candidate_year"] = (
        selection.result["latest_candidate_year"]
    )

    coverage["requested_round"] = selection.round_no

    coverage["historical_only"] = (
        selection.result.get("admission_scope_policy")
        == "HISTORICAL_CATEGORY_ONLY"
    )

    # How the server is configured is nobody else's business.
    for key in ("is_demo", "runtime_mode", "production_approved", "payment_allowed", "simulated_checkout_only"):
        coverage.pop(key, None)

    if len(_options_cache) > 2000:
        _options_cache.clear()
    _options_cache[cache_key] = (time.monotonic() + _OPTIONS_TTL, coverage)
    return coverage


@router.post("/simple/draft", status_code=201)
def simple_draft(
    body: SimpleAdmissionInput,
    db: Session = Depends(get_db),
    user: User = Depends(current_user)
):

    from .student_intelligence import student_coverage

    if user.role != "student":
        raise HTTPException(403, "Student account required")

    selection = simple_selection(db, body)

    coverage = student_coverage(db, selection)

    if not coverage["can_continue"]:
        raise HTTPException(
            409,
            "No usable recommendations for these details"
        )

    p = Prediction(
        user_id=user.id,
        exam=selection.exam,
        rank=selection.rank,
        category=selection.category,
        evidence_year=selection.evidence_year,
        round_no=selection.round_no,
        quota=selection.quota,
        interests=[],
        location=getattr(selection, "location", "Any"),
        budget="Any",
        result=selection.result
    )

    db.add(p)
    db.commit()
    db.refresh(p)
    log_event('prediction', 'prediction_created',
              f'{p.exam} rank {int(p.rank):,} · {p.category} · Round {p.round_no}', user=user, resource=p.id,
              details={'exam': p.exam, 'rank': str(p.rank), 'category': p.category, 'round': p.round_no,
                       'branch': body.branch, 'second_branch': body.second_branch, 'location': p.location})

    return {
        "id": p.id,
        "status": p.status,
        "price_inr": price_inr(db)
    }


class ProgrammeSelection(BaseModel):
    programme_ids: list[str] = Field(max_length=MAX_SAVED)


@router.post('/coverage')
def coverage(body: DraftInput, db: Session = Depends(get_db)):
    # No login, payment, database writes or report creation.
    if body.evidence_year is None:
        raise HTTPException(422, 'Select reference year, round and quota')
    from .student_intelligence import student_coverage

    return student_coverage(db,body)


@router.post('/draft', status_code=201)
def draft(body: DraftInput, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != 'student':
        raise HTTPException(403, 'Student account required')
    p = Prediction(user_id=user.id, budget='Any', **body.model_dump())
    db.add(p)
    db.commit()
    db.refresh(p)
    return {'id': p.id, 'status': p.status, 'price_inr': price_inr(db)}


@router.get('')
def history(db: Session = Depends(get_db), user: User = Depends(current_user)):
    records = db.scalars(select(Prediction).where(Prediction.user_id == user.id)
                         .order_by(Prediction.created_at.desc()).limit(100)).all()
    return [{'id': p.id, 'exam': p.exam, 'rank': rank_text(p.rank), 'category': p.category,
             'evidence_year': p.evidence_year, 'round_no': p.round_no, 'quota': p.quota,
             'status': p.status, 'date': p.created_at.isoformat()} for p in records]


def paid_owned_report(prediction_id: str, user: User, db: Session, *, lock=False) -> Prediction:
    if user.role != 'student':
        raise HTTPException(403, 'Student account required')
    stmt = select(Prediction).where(Prediction.id == prediction_id, Prediction.user_id == user.id)
    if lock:
        stmt = stmt.with_for_update()
    p = db.scalar(stmt)
    if not p:
        raise HTTPException(404, 'Prediction not found')
    if p.status == 'paid_pending_report':
        raise HTTPException(
            409,
            'Payment received. Report pending. Retry from My reports.'
        )
    if p.status == 'refunded':
        raise HTTPException(410, 'This report was refunded, so it is closed. You can start a new one any time.')
    if p.status != 'paid' or not db.scalar(select(Payment.id).where(
            Payment.prediction_id == p.id, Payment.user_id == user.id, Payment.status.in_(('PAID', 'REFUNDED'))).limit(1)):
        # The report's own status is never enough: there must be a confirmed payment by this student.
        raise HTTPException(402, 'Payment required to access this report')
    return p


@router.get('/{prediction_id}/shortlist')
def get_shortlist(prediction_id: str, db: Session = Depends(get_db),
                  user: User = Depends(current_user)):
    p = paid_owned_report(prediction_id, user, db)
    return shortlist_response(p)


@router.put('/{prediction_id}/shortlist')
def replace_shortlist(prediction_id: str, body: ProgrammeSelection,
                      db: Session = Depends(get_db), user: User = Depends(current_user)):
    # Lock the owned row so concurrent saves do not silently overwrite each other.
    p = paid_owned_report(prediction_id, user, db, lock=True)
    catalogue = programme_catalogue(p)
    validate_programme_ids(body.programme_ids, catalogue)
    new_saved = list(body.programme_ids)
    old_saved = saved_ids(p, catalogue)
    if new_saved != old_saved:
        # JSON column mutation MUST replace the dict (SQLAlchemy change detection).
        p.result = {**(p.result or {}), 'shortlist_programme_ids': new_saved}
        db.commit()
    return shortlist_response(p)


@router.post('/{prediction_id}/compare')
def compare_programmes(prediction_id: str, body: ProgrammeSelection,
                       db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = paid_owned_report(prediction_id, user, db)
    return comparison_response(p, body.programme_ids)


@router.get('/{prediction_id}')
def detail(prediction_id: str, db: Session = Depends(get_db),
           user: User = Depends(current_user)):
    p = paid_owned_report(prediction_id, user, db)
    return {'id': p.id, 'exam': p.exam, 'rank': rank_text(p.rank), 'category': p.category,
             'evidence_year': p.evidence_year, 'round_no': p.round_no, 'quota': p.quota,
            'interests': p.interests, 'location': p.location,
            'date': p.created_at.isoformat(), 'result': view_result(p)}
