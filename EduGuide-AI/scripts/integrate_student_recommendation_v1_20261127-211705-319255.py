import sys
import json
import hashlib
import shutil

from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])

previous = json.loads(
    (
        ROOT / "data/verification"
        / "production-identity-v1-20261127-211043-356694"
        / "summary.json"
    ).read_text(encoding="utf-8-sig")
)

assert previous["production_release_guards"] == "PASS"
assert previous["historical_api_regression"] == "PASS"
assert previous["approved_records"] == 0

changes = {}
originals = {}

def read(relative):
    if relative in changes:
        return changes[relative]

    originals.setdefault(
        relative, (ROOT / relative).read_bytes()
    )

    return originals[relative].decode(
        "utf-8-sig"
    ).replace("\r\n", "\n")

def replace(relative, old, new, count=1):
    source = read(relative)

    assert source.count(old) == count, (
        relative, old, source.count(old)
    )

    changes[relative] = source.replace(old, new)

def create(relative, source):
    assert not (ROOT / relative).exists(), relative
    changes[relative] = source

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

# ========================================
# 1. Historical category vocabulary
# ========================================

GENERAL_OLD = """
1G 1K 1R 2AG 2AK 2AR 2BG 2BK 2BR
3AG 3AK 3AR 3BG 3BK 3BR
GM GMK GMR SCG SCK SCR STG STK STR
""".split()

HK_OLD = """
1H 1KH 1RH 2AH 2AKH 2ARH 2BH 2BKH 2BRH
3AH 3AKH 3ARH 3BH 3BKH 3BRH
GMH GMKH GMRH SCH SCKH SCRH STH STKH STRH
""".split()

GENERAL_NEW = """
1G 1K 1R 2AG 2AK 2AR 2BG 2BK 2BR
3AG 3AK 3AR 3BG 3BK 3BR
GM GMK GMP GMR NRI OPN OTH
S1G S1K S1R S2G S2K S2R
S3G S3K S3R S4G S4K S4R
STG STK STR
""".split()

HK_NEW = """
1H 1KH 1RH 2AH 2AKH 2ARH 2BH 2BKH 2BRH
3AH 3AKH 3ARH 3BH 3BKH 3BRH
GMH GMKH GMPH GMRH
S1H S1KH S1RH S2H S2KH S2RH
S3H S3KH S3RH S4H S4KH S4RH
STH STKH STRH
""".split()

CATEGORY_SETS = {
    "KCET_OLD_GENERAL": GENERAL_OLD,
    "KCET_OLD_HK": HK_OLD,
    "KCET_2026_GENERAL": GENERAL_NEW,
    "KCET_2026_HK": HK_NEW,
    "COMEDK": ["GM", "KKR"]
}

create(
    "backend/app/core/admission_scope.py",
    "CATEGORY_SETS = " + repr(CATEGORY_SETS) + "\n" + r'''

def allowed_categories(exam, year, quota):
    if exam == "COMEDK":
        return CATEGORY_SETS["COMEDK"] if quota == "GENERAL" else []

    if exam != "KCET" or quota not in {"GENERAL", "HK"}:
        return []

    period = "2026" if year == 2026 else "OLD"
    return CATEGORY_SETS[f"KCET_{period}_{quota}"]


def validate_scope(exam, category, year, round_no, quota):

    if year not in range(2022, 2027):
        raise ValueError("Unsupported historical reference year")

    max_round = 4 if exam == "COMEDK" and year == 2026 else 3

    if round_no not in range(1, max_round + 1):
        raise ValueError("Unsupported counselling round")

    if category not in allowed_categories(exam, year, quota):
        raise ValueError(
            "Category is not supported for this examination, year and quota"
        )
'''
)

# ========================================
# 2. Persist exact student selection
# ========================================

models = "backend/app/core/models.py"

replace(
    models,
    """    rank: Mapped[Decimal] = mapped_column(Numeric(14, 6))
    category: Mapped[str] = mapped_column(String(30))""",
    """    rank: Mapped[Decimal] = mapped_column(Numeric(14, 6))
    category: Mapped[str] = mapped_column(String(30))
    evidence_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    round_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quota: Mapped[str | None] = mapped_column(String(30), nullable=True)"""
)

create(
    "backend/alembic/versions/0008_student_admission_scope.py",
    '''
"""Persist explicit historical reference year, round and quota."""

from alembic import op
import sqlalchemy as sa

revision = "0008_student_admission_scope"
down_revision = "0007_student_rank_precision"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("predictions", sa.Column(
        "evidence_year", sa.Integer(), nullable=True
    ))
    op.add_column("predictions", sa.Column(
        "round_no", sa.Integer(), nullable=True
    ))
    op.add_column("predictions", sa.Column(
        "quota", sa.String(30), nullable=True
    ))


def downgrade():
    raise RuntimeError(
        "Automatic downgrade would discard stored admission preferences."
    )
'''
)

# ========================================
# 3. Exact-scope recommendation engine
# ========================================

create(
    "backend/app/features/predictions/scoped_engine.py",
    r'''
"""Exact historical comparison. Not a probabilistic admission forecast."""

from collections import Counter
from decimal import Decimal
import re

from sqlalchemy import select

from app.core.models import AdmissionSource, AdmissionCutoff, Cutoff
from app.core.config import get_settings
from app.core.ranks import validate_student_rank, rank_text
from app.core.admission_scope import validate_scope
from app.core.programme_identity import internal_programme_identity
from app.core.production_release import production_release_blocked
from app.features.career.service import branch_relevance


def has_explicit_scope(prediction):
    return any(
        getattr(prediction, field, None) is not None
        for field in ("evidence_year", "round_no", "quota")
    )


def scope_of(prediction):
    scope = {
        "exam": prediction.exam,
        "category": prediction.category,
        "evidence_year": prediction.evidence_year,
        "round_no": prediction.round_no,
        "quota": prediction.quota
    }

    validate_scope(
        scope["exam"], scope["category"],
        scope["evidence_year"], scope["round_no"], scope["quota"]
    )

    return scope


def source_rows(db, scope):

    if production_release_blocked(get_settings()):
        return "PRODUCTION_RELEASE_BLOCKED", []

    exam = scope["exam"]
    year = scope["evidence_year"]
    round_no = scope["round_no"]
    quota = scope["quota"]
    category = scope["category"]

    # Accept the two known representations of the SAME round.
    # Do not infer extended rounds or switch to the latest round.
    labels = [str(round_no), f"Round {round_no}"]

    sources = db.scalars(
        select(AdmissionSource).where(
            AdmissionSource.exam == exam,
            AdmissionSource.year == year,
            AdmissionSource.round.in_(labels),
            AdmissionSource.quota == quota,
            AdmissionSource.status == "published",
            AdmissionSource.is_current.is_(True)
        )
    ).all()

    if len(sources) > 1:
        return "AMBIGUOUS_SOURCE", []

    if sources:

        source = sources[0]

        records = db.scalars(
            select(AdmissionCutoff).where(
                AdmissionCutoff.source_id == source.id,
                AdmissionCutoff.category == category
            )
        ).all()

        rows = [{
            "college": cut.college,
            "college_code": cut.college_code,
            "branch": cut.branch,
            "branch_code": cut.branch_code,
            "category": cut.category,
            "closing_rank": rank_text(cut.closing_rank),
            "year": source.year,
            "round": str(round_no),
            "quota": source.quota,
            "source_id": source.id,
            "source_url": source.official_url,
            "source_sha256": source.document_sha256,
            "source_csv_sha256": source.upload_sha256,
            "source_type": "PUBLISHED DATA - DEMO ENVIRONMENT ONLY",
            "is_demo": True
        } for cut in records]

        return (
            "DEMO_COVERAGE_AVAILABLE" if rows else "CATEGORY_NO_RECORDS",
            rows
        )

    # Synthetic bootstrap records are for local demonstrations only.
    # Exact same year, round, category and GENERAL quota.
    if get_settings().demo and quota == "GENERAL":

        demo = db.scalars(
            select(Cutoff).where(
                Cutoff.exam == exam,
                Cutoff.year == year,
                Cutoff.round.in_(labels),
                Cutoff.category == category,
                Cutoff.is_demo.is_(True)
            )
        ).all()

        if demo:
            return "SYNTHETIC_DEMO_COVERAGE", [{
                "college": cut.college,
                "college_code": cut.college_code,
                "branch": cut.branch,
                "branch_code": cut.branch_code,
                "category": cut.category,
                "closing_rank": rank_text(cut.closing_rank),
                "year": cut.year,
                "round": str(round_no),
                "quota": "GENERAL",
                "source_id": None,
                "source_url": None,
                "source_sha256": None,
                "source_csv_sha256": None,
                "source_type": "SYNTHETIC DEMONSTRATION ONLY",
                "is_demo": True
            } for cut in demo]

    return "SOURCE_UNAVAILABLE", []


def programme_rows(scope, rows):

    prepared = []
    counts = Counter()

    for row in rows:

        identity = internal_programme_identity(
            scope["exam"],
            scope["evidence_year"],
            row["college_code"],
            row["college"],
            row["branch"],
            row.get("branch_code")
        )

        item = {
            **row,
            "internal_programme_id": identity["internal_programme_id"],
            "official_course_code": None,
            "official_identity_approved": False,
            "cross_year_equivalence_approved": False
        }

        counts[item["internal_programme_id"]] += 1
        prepared.append(item)

    return [
        row for row in prepared
        if counts[row["internal_programme_id"]] == 1
    ]


def scoped_coverage(db, prediction):

    scope = scope_of(prediction)

    status, rows = source_rows(db, scope)

    valid = programme_rows(scope, rows)

    if rows and not valid:
        status = "AMBIGUOUS_PROGRAMME_IDENTITY"

    return {
        "selection": scope,
        "coverage_status": status,
        "matching_programmes": len(valid),
        "can_continue": bool(valid),
        "is_demo": get_settings().demo,
        "production_approved": False
    }


def scoped_result(db, prediction):

    scope = scope_of(prediction)

    rank = validate_student_rank(
        prediction.rank, prediction.exam
    )

    status, rows = source_rows(db, scope)

    matches = programme_rows(scope, rows)

    if rows and not matches:
        status = "AMBIGUOUS_PROGRAMME_IDENTITY"

    priorities = {
        "historically_within": 0,
        "near_historical_cutoff": 1,
        "historically_above": 2
    }

    for item in matches:

        cutoff = Decimal(item["closing_rank"])

        item["fit"] = (
            "historically_within" if rank <= cutoff
            else "near_historical_cutoff"
            if rank <= cutoff * Decimal("1.15")
            else "historically_above"
        )

        note, score = branch_relevance(
            item.get("branch_code") or "",
            prediction.interests or []
        )

        item.update({
            "interest_note": note,
            "interest_score": score,
            "rank_margin": rank_text(cutoff - rank),
            "admission_probability": None,
            "history": [{
                "year": item["year"],
                "round": item["round"],
                "closing_rank": item["closing_rank"],
                "source_url": item["source_url"],
                "source_id": item["source_id"]
            }]
        })

    matches.sort(key=lambda row: (
        priorities[row["fit"]],
        -row["interest_score"],
        abs(Decimal(row["closing_rank"]) - rank),
        row["internal_programme_id"]
    ))

    return {
        "version": "historical-scoped-v1",
        "is_demo": get_settings().demo,
        "production_approved": False,
        "selection": scope,
        "coverage_status": status,
        "source_years": [scope["evidence_year"]] if matches else [],
        "matching_programmes": len(matches),
        "ambiguous_rows_excluded": len(rows) - len(matches),
        "recommendations": matches[:40],
        "admission_probability": None,
        "notice": (
            "Development demonstration only. Historical cutoff "
            "comparison is not a guarantee of admission."
            if matches else
            "No usable records for this exact selection. "
            "No alternate year, category or quota has been substituted."
        ),
        "methodology": (
            "Exact exam, historical year, round, quota and category. "
            "The near-cutoff 15 percent band is descriptive, "
            "not a calibrated probability. "
            "Location and fee preferences are not verified filters."
        )
    }
'''
)

# ========================================
# 4. Student API and coverage endpoint
# ========================================

routes = "backend/app/features/predictions/routes.py"

replace(
    routes,
    "from pydantic import BaseModel, Field, field_validator",
    """from pydantic import BaseModel, Field, field_validator, model_validator
from app.core.admission_scope import validate_scope
from .scoped_engine import scoped_coverage"""
)

replace(
    routes,
    "    @field_validator('rank', mode='before')",
    """    evidence_year: int | None = Field(default=None, strict=True)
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

    @field_validator('rank', mode='before')"""
)

replace(
    routes,
    "@router.post('/draft', status_code=201)",
    """@router.post('/coverage')
def coverage(body: DraftInput, db: Session = Depends(get_db)):
    # No login, payment, database writes or report creation.
    if body.evidence_year is None:
        raise HTTPException(422, 'Select reference year, round and quota')
    return scoped_coverage(db, body)


@router.post('/draft', status_code=201)"""
)

replace(
    routes,
    "'rank': rank_text(p.rank), 'category': p.category,",
    """'rank': rank_text(p.rank), 'category': p.category,
             'evidence_year': p.evidence_year, 'round_no': p.round_no, 'quota': p.quota,""",
    count=2
)

# ========================================
# 5. Connect engine to purchased reports
# ========================================

service = "backend/app/features/predictions/service.py"

replace(
    service,
    "settings=get_settings()",
    """from .scoped_engine import has_explicit_scope, scoped_result

settings=get_settings()"""
)

replace(
    service,
    "        return unavailable_result()",
    """        return unavailable_result()
    if has_explicit_scope(prediction):
        return scoped_result(db, prediction)"""
)

# Keep the legacy report ID behaviour for existing snapshots.
# New scoped reports carry their own deterministic identity.

shortlist = "backend/app/features/predictions/shortlist.py"

replace(
    shortlist,
    """    college = str(item.get('college_code')""",
    """    internal_id = item.get('internal_programme_id')
    if isinstance(internal_id, str) and len(internal_id) == 64:
        return internal_id
    college = str(item.get('college_code')"""
)

# ========================================
# 6. Checkout coverage restriction
# ========================================

payments = "backend/app/features/payments/routes.py"

replace(
    payments,
    "from app.core.production_release import require_production_release",
    """from app.core.production_release import require_production_release
from app.features.predictions.scoped_engine import (
    has_explicit_scope, scoped_coverage
)"""
)

replace(
    payments,
    "    assert_checkout_consent(db,p,user)",
    """    if has_explicit_scope(p):
        coverage = scoped_coverage(db, p)
        if not coverage["can_continue"]:
            raise HTTPException(
                409, "No usable coverage for the selected year, round, quota and category."
            )
    assert_checkout_consent(db,p,user)"""
)

# ========================================
# 7. Frontend preference integration
# ========================================

frontend_categories = json.dumps(
    CATEGORY_SETS, separators=(",", ":")
)

create(
    "frontend/src/lib/admissionScope.js",
    "export const CATEGORY_SETS = " + frontend_categories + "\n" + r'''
export function categoryOptions(exam, year, quota) {
  if (exam === 'COMEDK') {
    return quota === 'GENERAL' ? CATEGORY_SETS.COMEDK : []
  }
  if (exam !== 'KCET') return []
  const period = Number(year) === 2026 ? '2026' : 'OLD'
  return CATEGORY_SETS[`KCET_${period}_${quota}`] || []
}

export function roundOptions(exam, year) {
  return exam === 'COMEDK' && Number(year) === 2026
    ? [1, 2, 3, 4]
    : [1, 2, 3]
}

export function validScope(form) {
  return [2022,2023,2024,2025,2026].includes(form.evidence_year)
    && roundOptions(form.exam,form.evidence_year).includes(form.round_no)
    && categoryOptions(form.exam,form.evidence_year,form.quota).includes(form.category)
}
'''
)

predict = "frontend/src/pages/Predict.jsx"

replace(
    predict,
    "import {api,formatRank,validRank} from '../lib/api'",
    """import {api,formatRank,validRank} from '../lib/api'
import {categoryOptions,roundOptions,validScope} from '../lib/admissionScope'"""
)

replace(
    predict,
    "const initial={exam:'KCET',rank:'',category:'GM',",
    """const initial={exam:'KCET',rank:'',category:'GM',evidence_year:2025,round_no:2,quota:'GENERAL',"""
)

replace(
    predict,
    "const categories={KCET:['GM','1G','2AG','2BG','3AG','3BG','SCG','STG','EWS'],COMEDK:['GM','KKR']}",
    """const years=[2026,2025,2024,2023,2022]"""
)

replace(
    predict,
    " const canNext=validRank(form.rank,form.exam)",
    """ const updateScope=(name,value)=>setForm(old=>{
   const next={...old,[name]:value}
   if(next.exam==='COMEDK')next.quota='GENERAL'
   if(!roundOptions(next.exam,next.evidence_year).includes(next.round_no))next.round_no=1
   const options=categoryOptions(next.exam,next.evidence_year,next.quota)
   if(!options.includes(next.category))next.category=next.quota==='HK'?'GMH':'GM'
   return next
 })
 const canNext=validRank(form.rank,form.exam)&&validScope(form)"""
)

replace(
    predict,
    "onClick={()=>{update('exam',x);update('category','GM')}}",
    "onClick={()=>updateScope('exam',x)}"
)

replace(
    predict,
    "{categories[form.exam].map(x=>",
    "{categoryOptions(form.exam,form.evidence_year,form.quota).map(x=>"
)

replace(
    predict,
    """</div></Field><div className="form-grid"><Field label="Your rank" """,
    """</div></Field>
 <div className="form-grid">
   <Field label="Historical reference year" required>
     <select className="input select" value={form.evidence_year} onChange={e=>updateScope('evidence_year',Number(e.target.value))}>
       {years.map(x=><option key={x} value={x}>{x}</option>)}
     </select>
   </Field>
   <Field label="Counselling round" required>
     <select className="input select" value={form.round_no} onChange={e=>updateScope('round_no',Number(e.target.value))}>
       {roundOptions(form.exam,form.evidence_year).map(x=><option key={x} value={x}>Round {x}</option>)}
     </select>
   </Field>
 </div>
 {form.exam==='KCET'&&<Field label="Seat quota" required>
   <select className="input select" value={form.quota} onChange={e=>updateScope('quota',e.target.value)}>
     <option value="GENERAL">General</option>
     <option value="HK">Hyderabad-Karnataka (HK)</option>
   </select>
 </Field>}
 <div className="info-inline"><Info size={17}/> Reference year selects historical evidence, not a future admission year. Select only a category and quota for which you are eligible.</div>
 <div className="form-grid"><Field label="Your rank" """
)

replace(
    predict,
    "['Category',form.category]",
    """['Category',form.category],['Reference year',form.evidence_year],['Counselling round',form.round_no],['Quota',form.quota]"""
)

# Check exact coverage before asking students to authenticate.

source = read(predict)

start = source.index(" const begin=()=>")
end = source.index(" const requestOtp=", start)

changes[predict] = source[:start] + r'''
 const begin=async()=>{
   if(busy)return
   if(!canNext){
     setStep(0)
     notify.error('Check your rank and admission preferences')
     return
   }
   if(!legal?.documents||!termsAccepted||!disclaimerAccepted){
     notify.error('Review and accept both required acknowledgments')
     return
   }
   setBusy(true)
   setError('')
   try{
     const coverage=await api('/predictions/coverage',{
       method:'POST',
       body:{...form,rank:String(form.rank)}
     })
     if(!coverage.can_continue){
       const messages={
         PRODUCTION_RELEASE_BLOCKED:'Admission guidance is not available for purchase yet.',
         SOURCE_UNAVAILABLE:'No available source for this exact year, round and quota.',
         CATEGORY_NO_RECORDS:'No records for the selected category.',
         AMBIGUOUS_SOURCE:'The selected source is under review.',
         AMBIGUOUS_PROGRAMME_IDENTITY:'Programme identities are under review.'
       }
       throw Error(messages[coverage.coverage_status]||'Matching coverage is unavailable.')
     }
     if(user){
       await doPayment()
       return
     }
     setAuthOpen(true)
     setOtpStage('email')
   }catch(e){
     notify.error(e.message)
     setError(e.message)
   }finally{
     setBusy(false)
   }
 }
''' + source[end:]

# ========================================
# 8. Integration tests
# ========================================

create(
    "backend/tests/test_student_scope_runtime.py",
    r'''
import os
import json

from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import text
from sqlalchemy.engine import make_url
from alembic.config import Config
from alembic import command

from fastapi.testclient import TestClient

url = make_url(os.environ["DATABASE_URL"])

assert url.host == "eduguide-scope-db"
assert url.database == "student_scope_test"
assert url.username == "scope_test"

from app.core.config import get_settings
from app.core.database import engine, SessionLocal
from app.core.models import (
    User, Prediction, DataImport,
    AdmissionSource, AdmissionCutoff
)
from app.core.security import current_user
from app.features.predictions.service import generate_result
from app.features.predictions.shortlist import view_result
from app.features.predictions.scoped_engine import scoped_coverage
from app.main import app

assert get_settings().demo
assert make_url(get_settings().database_url) == url

command.upgrade(
    Config("/app/alembic.ini"),
    "0007_student_rank_precision"
)

with SessionLocal() as db:

    user = User(
        email="scope-test@example.invalid",
        role="student"
    )
    db.add(user)
    db.flush()

    # Insert an old-style record before adding new columns.
    old_id = "legacy-test-prediction"

    db.execute(text("""
        INSERT INTO predictions
        (id,user_id,exam,rank,category,interests,location,budget,status,created_at)
        VALUES
        (:id,:user_id,'KCET',1234,'GM','[]','Any','Any','awaiting_payment',CURRENT_TIMESTAMP)
    """), {"id": old_id, "user_id": user.id})

    user_id = user.id
    db.commit()

command.upgrade(
    Config("/app/alembic.ini"),
    "0008_student_admission_scope"
)

with SessionLocal() as db:
    old = db.get(Prediction, old_id)
    assert old.rank == Decimal("1234")
    assert old.evidence_year is None
    assert old.round_no is None
    assert old.quota is None

print("MIGRATION_0008: PASS")
print("LEGACY_PREDICTION_PRESERVATION: PASS")


def seed(db, exam, year, rnd, quota, category, rank, code):

    batch = DataImport(
        filename="synthetic-scope-test.csv",
        uploaded_by=user_id,
        status="published",
        rows=[],
        errors=[]
    )
    db.add(batch)
    db.flush()

    source = AdmissionSource(
        import_id=batch.id,
        exam=exam, year=year, round=str(rnd),
        quota=quota, status="published", is_current=True,
        upload_sha256="0"*64
    )
    db.add(source)
    db.flush()

    db.add(AdmissionCutoff(
        source_id=source.id,
        college_code=code,
        college="Synthetic test institution "+code,
        branch_code="CSE",
        branch="Computer Science and Engineering",
        category=category,
        closing_rank=Decimal(rank)
    ))


with SessionLocal() as db:

    seed(db,"KCET",2025,1,"GENERAL","GM","100.123456","GENERAL")
    seed(db,"KCET",2025,1,"HK","GMH","200.123456","HK")
    seed(db,"KCET",2025,2,"GENERAL","GM","300","ROUND2")
    seed(db,"KCET",2024,1,"GENERAL","GM","400","YEAR2024")
    seed(db,"KCET",2026,1,"GENERAL","S1G","500","NEWCATEGORY")
    seed(db,"COMEDK",2026,4,"GENERAL","GM","600","COMEDK4")

    db.commit()

app.dependency_overrides[current_user] = lambda: SimpleNamespace(
    id=user_id, role="student"
)

client = TestClient(app)

base = {
    "exam": "KCET",
    "rank": "100.123456",
    "category": "GM",
    "evidence_year": 2025,
    "round_no": 1,
    "quota": "GENERAL",
    "interests": ["Software Development"]
}

cases = [
    ({}, "GENERAL"),
    ({"quota":"HK","category":"GMH"}, "HK"),
    ({"round_no":2}, "ROUND2"),
    ({"evidence_year":2024}, "YEAR2024"),
    ({"evidence_year":2026,"category":"S1G"}, "NEWCATEGORY"),
    ({
        "exam":"COMEDK","rank":"600",
        "evidence_year":2026,"round_no":4
    }, "COMEDK4")
]

for changes, code in cases:

    payload = {**base, **changes}

    response = client.post(
        "/api/v1/predictions/coverage", json=payload
    )

    assert response.status_code == 200, response.text
    assert response.json()["can_continue"]
    assert response.json()["matching_programmes"] == 1

    response = client.post(
        "/api/v1/predictions/draft", json=payload
    )

    assert response.status_code == 201, response.text

    prediction_id = response.json()["id"]

    with SessionLocal() as db:

        p = db.get(Prediction, prediction_id)

        assert p.evidence_year == payload["evidence_year"]
        assert p.round_no == payload["round_no"]
        assert p.quota == payload["quota"]

        result = generate_result(db,p)

        assert result["is_demo"] is True
        assert result["matching_programmes"] == 1

        item = result["recommendations"][0]

        assert item["college_code"] == code
        assert item["category"] == payload["category"]
        assert item["quota"] == payload["quota"]
        assert item["year"] == payload["evidence_year"]
        assert item["round"] == str(payload["round_no"])
        assert item["official_course_code"] is None
        assert item["admission_probability"] is None

        if code == "GENERAL":
            assert item["closing_rank"] == "100.123456"
            assert item["fit"] == "historically_within"
            assert item["interest_score"] > 0

        json.dumps(result)

        p.result = result
        viewed = view_result(p)

        assert viewed["recommendations"][0]["programme_id"] == (
            item["internal_programme_id"]
        )

    print("EXACT_SCOPE_CASE:", code, "| PASS")


invalid = [
    {"quota":"HK","category":"GM"},
    {"quota":"GENERAL","category":"GMH"},
    {"evidence_year":2026,"category":"SCG"},
    {"evidence_year":2025,"category":"S1G"},
    {"round_no":4},
    {"evidence_year":2027},
    {"round_no":None},
    {"exam":"COMEDK","rank":"100","quota":"HK","category":"GMH"},
    {"exam":"COMEDK","rank":"100","round_no":4}
]

for overrides in invalid:

    response = client.post(
        "/api/v1/predictions/draft",
        json={**base, **overrides}
    )

    assert response.status_code == 422, response.text

print("VALID_SCOPED_CASES:", len(cases))
print("INVALID_SCOPED_CASES:", len(invalid))


missing = [
    {"round_no":3},
    {"category":"2AG"},
    {"evidence_year":2022},
    {"evidence_year":2026,"round_no":3}
]

for overrides in missing:

    response = client.post(
        "/api/v1/predictions/coverage",
        json={**base, **overrides}
    )

    assert response.status_code == 200
    assert response.json()["matching_programmes"] == 0
    assert not response.json()["can_continue"]

print("MISSING_COVERAGE_NO_FALLBACK: PASS")

# Confirm that checkout stops before a payment is created.

payload = {**base, "round_no":3}

response = client.post(
    "/api/v1/predictions/draft", json=payload
)

assert response.status_code == 201

response = client.post(
    "/api/v1/payments/create-order",
    json={"prediction_id": response.json()["id"]}
)

assert response.status_code == 409, response.text
assert "coverage" in response.json()["detail"]

with engine.connect() as conn:

    assert conn.scalar(
        text("SELECT count(*) FROM payments")
    ) == 0

print("EMPTY_COVERAGE_PAYMENT_BLOCK: PASS")

# Simulated production environment: no live DB or provider.

settings = get_settings()
settings.environment = "production"

response = client.post(
    "/api/v1/predictions/coverage", json=base
)

assert response.status_code == 200
assert response.json()["coverage_status"] == "PRODUCTION_RELEASE_BLOCKED"
assert not response.json()["can_continue"]

settings.environment = "demo"

print("PRODUCTION_PREFLIGHT_BLOCK: PASS")
print("EXACT_DECIMAL_RESULT: PASS")
print("INTEREST_RELEVANCE: PASS")
print("PROGRAMME_IDENTITY_IN_RESULT: PASS")
print("LIVE_DATABASE_MIGRATION: NO")
print("PAYMENT_PROVIDER_CALLS: NONE")
print("STUDENT_SCOPED_ENGINE: PASS")

app.dependency_overrides.clear()
engine.dispose()
'''
)

# ========================================
# 9. Safe source installation
# ========================================

for relative, content in changes.items():
    if relative.endswith(".py"):
        compile(content, relative, "exec")

for relative, raw in originals.items():

    path = ROOT / relative

    assert path.read_bytes() == raw

    backup = OUT / "backups" / relative

    backup.parent.mkdir(parents=True, exist_ok=True)

    shutil.copy2(path, backup)

written = []

try:
    for relative, content in changes.items():

        written.append(relative)

        (ROOT / relative).write_text(
            content, encoding="utf-8"
        )

except Exception:
    for relative in written:
        path = ROOT / relative

        if relative in originals:
            path.write_bytes(originals[relative])
        else:
            path.unlink(missing_ok=True)

    raise

manifest = {}

for relative in changes:

    manifest[relative] = {
        "before": sha(originals[relative]) if relative in originals else None,
        "after": sha((ROOT / relative).read_bytes())
    }

    print("PATCHED:", relative)

(OUT / "source-change-manifest.json").write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

print("CHANGED_FILES:", len(changes))
print("SOURCE_UPGRADE: PASS")
print("MIGRATION_CREATED: 0008_student_admission_scope")
print("LIVE_DATABASE_MIGRATION: NO")
