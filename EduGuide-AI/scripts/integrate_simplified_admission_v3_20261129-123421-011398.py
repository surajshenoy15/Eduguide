import sys
import json
import hashlib
import re

from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])
mode = sys.argv[3]

manifest_path = out / "source-change-manifest.json"
backup = out / "backups"


def sha(value):
    return hashlib.sha256(value).hexdigest()


if mode == "rollback":

    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )

    for name, info in manifest.items():

        path = root / name

        actual = (
            sha(path.read_bytes())
            if path.exists() else None
        )

        if actual == info["before"]:
            continue

        assert actual == info["after"], (
            "Unexpected external change", name
        )

        if info["before"] is None:
            path.unlink()
        else:
            path.write_bytes(
                (backup / name).read_bytes()
            )

    print("SIMPLIFIED_ADMISSION_ROLLBACK: PASS")
    sys.exit(0)


changes = {}

expected = {}

for directory in [
    "unified-student-recovery-v3-20261128-234612-718852",
    "product-scope-v3-20261129-120253-266841",
    "professional-ui-v2-20261129-121601-545228"
]:

    manifest = json.loads(
        (
            root / "data/verification" / directory
            / "source-change-manifest.json"
        ).read_text(encoding="utf-8-sig")
    )

    expected.update({
        name: info["after"]
        for name, info in manifest.items()
    })


def read(name):

    raw = (root / name).read_bytes()

    if name in expected:

        assert sha(raw) == expected[name], (
            "Source checksum mismatch", name
        )

    return raw.decode("utf-8-sig").replace("\r\n", "\n")


def replace(source, old, new):

    assert source.count(old) == 1, (
        "Unexpected source anchor", old[:160]
    )

    return source.replace(old, new)


def create(name, source):

    assert not (root / name).exists(), (
        "New source already exists", name
    )

    changes[name] = source


# ==========================================
# 1. Automatic admission scope intelligence
# ==========================================

create(
    "backend/app/features/predictions/automatic_scope.py",
    r'''
"""Resolve admission evidence without student-selected history."""

from collections import Counter
from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import select, func

from app.core.admission_scope import allowed_categories
from app.core.models import CandidateAdmissionSource

from .dynamic_forecast import (
    normalize,
    load_versions,
    resolve_versions
)

INPUT_VERSION = "simple-admission-v3"


def selected_branch(prediction):

    metadata = getattr(prediction, "result", None) or {}

    if metadata.get("admission_input_version") != INPUT_VERSION:
        return None

    branch = metadata.get("selected_branch")

    if not isinstance(branch, str) or not branch.strip():
        raise ValueError("Missing persisted branch selection")

    return normalize(branch)


def latest_candidate_year(db, exam, quota):

    current_year = datetime.now(timezone.utc).year

    year = db.scalar(
        select(func.max(CandidateAdmissionSource.year))
        .where(
            CandidateAdmissionSource.exam == exam,
            CandidateAdmissionSource.quota == quota,
            CandidateAdmissionSource.year <= current_year
        )
    )

    if year is None:
        return None

    # The existing category taxonomy has been independently
    # prepared through the 2026 admission cycle.
    if year > 2026:
        raise ValueError(
            "New admission-year category taxonomy requires verification"
        )

    return int(year)


def category_scopes(db, exam):

    if exam not in {"KCET", "COMEDK"}:
        raise ValueError("Unsupported examination")

    quotas = (
        ["GENERAL", "HK"]
        if exam == "KCET" else ["GENERAL"]
    )

    scopes = {}

    for quota in quotas:

        year = latest_candidate_year(db, exam, quota)

        if year is None:
            continue

        for category in allowed_categories(exam, year, quota):

            if category in scopes:
                raise ValueError("Ambiguous category quota")

            scopes[category] = (year, quota)

    return scopes


def branch_catalogue(db, exam, category):

    category = normalize(category)

    scopes = category_scopes(db, exam)

    if category not in scopes:
        raise ValueError(
            "Unsupported category for this examination"
        )

    year, quota = scopes[category]

    versions, excluded = load_versions(
        db, exam, year + 1, 0, quota, category
    )

    resolved, conflicts = resolve_versions(versions)

    conflicting_rounds = [
        item["round"]
        for item in conflicts
        if item["year"] == year
    ]

    catalogue = {}

    # Use the newest usable round containing the exact branch.
    # Never silently switch to an older admission year.
    for (source_year, round_no), evidence in sorted(
        resolved.items()
    ):

        if source_year != year:
            continue

        # Do not fall back behind a conflicting newer version.
        if any(
            conflict_round >= round_no
            for conflict_round in conflicting_rounds
        ):
            continue

        counts = Counter(
            key[2]
            for key in evidence["records"]
        )

        for branch, count in counts.items():

            catalogue[branch] = {
                "branch": branch,
                "reference_year": year,
                "round_no": round_no,
                "quota": quota,
                "programme_count": count
            }

    return catalogue


def resolve_student(db, body):

    branch = normalize(body.branch)

    options = branch_catalogue(
        db, body.exam, body.category
    )

    if branch not in options:
        raise ValueError(
            "No usable evidence for this exact branch and category"
        )

    scope = options[branch]

    return SimpleNamespace(
        exam=body.exam,
        rank=body.rank,
        category=normalize(body.category),
        evidence_year=scope["reference_year"],
        round_no=scope["round_no"],
        quota=scope["quota"],
        location="Any",
        budget="Any",
        interests=[],
        result={
            "admission_input_version": INPUT_VERSION,
            "selected_branch": branch,
            "admission_scope_policy":
                "LATEST_USABLE_EXACT_BRANCH_ROUND"
        }
    )
'''
)


# ==========================================
# 2. Four-field public API
# ==========================================

name = "backend/app/features/predictions/routes.py"
source = read(name)

source = replace(
    source,
    'router = APIRouter(prefix=',
    'router = APIRouter(prefix='
)

source = replace(
    source,
    "class ProgrammeSelection(BaseModel):",
    r'''
class SimpleAdmissionInput(BaseModel):

    model_config = {"extra": "forbid"}

    exam: Literal["KCET", "COMEDK"]
    rank: Decimal
    category: str = Field(min_length=1, max_length=30)
    branch: str = Field(min_length=1, max_length=300)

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


@router.get("/simple/options")
def simple_options(
    exam: Literal["KCET", "COMEDK"],
    category: str | None = None,
    db: Session = Depends(get_db)
):

    from .automatic_scope import (
        category_scopes,
        branch_catalogue
    )

    require_simple_demo()

    try:

        categories = sorted(
            category_scopes(db, exam)
        )

        branches = []

        if category is not None:

            branches = [
                {
                    "value": name,
                    "label": name,
                    "programme_count": info["programme_count"]
                }
                for name, info in sorted(
                    branch_catalogue(
                        db, exam, category
                    ).items()
                )
            ]

        return {
            "exam": exam,
            "categories": categories,
            "branches": branches,
            "automatic_evidence_selection": True,
            "experimental": True
        }

    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post("/simple/coverage")
def simple_coverage(
    body: SimpleAdmissionInput,
    db: Session = Depends(get_db)
):

    from .student_intelligence import student_coverage

    selection = simple_selection(db, body)

    return student_coverage(db, selection)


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
        location="Any",
        budget="Any",
        result=selection.result
    )

    db.add(p)
    db.commit()
    db.refresh(p)

    from app.core.config import get_settings

    return {
        "id": p.id,
        "status": p.status,
        "price_inr": (
            get_settings().prediction_price_paise / 100
        )
    }


class ProgrammeSelection(BaseModel):'''
)

changes[name] = source


# ==========================================
# 3. Strict branch-aware recommendation engine
# ==========================================

name = "backend/app/features/predictions/student_intelligence.py"
source = read(name)

assert 'VERSION = "unified-student-demo-v2"' in source

source = replace(
    source,
    "from .dynamic_forecast import preview",
    """from .dynamic_forecast import preview, normalize

from .automatic_scope import (
    selected_branch,
    INPUT_VERSION
)"""
)

source = replace(
    source,
    "    reference_year = int(prediction.evidence_year)",
    """    branch = selected_branch(prediction)

    reference_year = int(prediction.evidence_year)"""
)

source = replace(
    source,
    """            row for row in items
            if any(""",
    """            row for row in items
            if (
                branch is None
                or normalize(row["branch"]) == branch
            )
            and any("""
)

# Filter before enrichment, student ranking and top-40 limit.

source = replace(
    source,
    """    result["results"].sort(key=student_order)""",
    """    result["results"].sort(key=student_order)

    if branch is not None:

        assert all(
            normalize(row["branch"]) == branch
            for row in result["results"]
        )"""
)

source = replace(
    source,
    """def student_coverage(db, prediction):

    if not enabled()""",
    """def student_coverage(db, prediction):

    if selected_branch(prediction) is not None and not enabled():

        return {
            "coverage_status": "PRODUCTION_RELEASE_BLOCKED",
            "matching_programmes": 0,
            "can_continue": False,
            "production_approved": False,
            "payment_allowed": False
        }

    if not enabled()"""
)

source = replace(
    source,
    """        "version":VERSION,
        "is_demo":True,""",
    """        "version":VERSION,
        **(
            {
                "admission_input_version": INPUT_VERSION,
                "selected_branch": selected_branch(prediction),
                "admission_scope_policy":
                    "LATEST_USABLE_EXACT_BRANCH_ROUND"
            }
            if selected_branch(prediction) is not None
            else {}
        ),
        "is_demo":True,"""
)

changes[name] = source


# Prevent legacy result-generation fallback from
# silently ignoring the branch for new drafts.

name = "backend/app/features/predictions/service.py"
source = read(name)

source = replace(
    source,
    "    if enabled() and has_explicit_scope(prediction):",
    """    from .automatic_scope import selected_branch

    if selected_branch(prediction) is not None and not enabled():
        return unavailable_result()

    if enabled() and has_explicit_scope(prediction):"""
)

changes[name] = source

payment_routes = read(
    "backend/app/features/payments/routes.py"
)

assert "coverage = student_coverage(db,p)" in payment_routes

print("EXISTING_CHECKOUT_COVERAGE_GUARD: VERIFIED")


# ==========================================
# 4. Preserve existing PDFs and add branch
#    details to newly generated reports
# ==========================================

source = read(
    "backend/app/features/reports/unified_pdf_v2.py"
)

source = replace(
    source,
    """            "Location: "+prediction.location""",
    """            "Preferred branch: "+result["selected_branch"]"""
)

source = replace(
    source,
    """        paragraph(
            "Interests: "+
            (
                ", ".join(prediction.interests)
                if prediction.interests
                else "Open to exploring"
            )
        ),
""",
    ""
)

create(
    "backend/app/features/reports/unified_pdf_simple_v3.py",
    source
)

name = "backend/app/features/reports/routes.py"
source = read(name)

source = replace(
    source,
    """        if version == "unified-student-demo-v2":
            from .unified_pdf_v2 import render_unified_pdf""",
    """        if version == "unified-student-demo-v2":

            if (p.result or {}).get(
                "admission_input_version"
            ) == "simple-admission-v3":

                from .unified_pdf_simple_v3 import render_unified_pdf

            else:

                from .unified_pdf_v2 import render_unified_pdf"""
)

changes[name] = source


# ==========================================
# 5. Replace old student prediction form
# ==========================================

name = "frontend/src/pages/Predict.jsx"

source = read(name)

assert "form.budget" not in source
assert "Historical reference year" in source

changes[name] = r'''
import React,{useEffect,useState} from 'react'
import {Link,useNavigate} from 'react-router-dom'
import {
 GraduationCap,Hash,Users,BookOpen,ArrowRight,
 ArrowLeft,Check,ShieldCheck,LockKeyhole,Info,Mail
} from 'lucide-react'
import {
 Header,Button,Modal,SecureNote,notify,useAuth
} from '../components/UI'
import {StatePanel} from '../components/DesignSystem'
import {api,formatRank,validRank,rupees} from '../lib/api'

const initial={
 exam:'KCET',
 rank:'',
 category:'',
 branch:''
}

export default function Predict(){

 const navigate=useNavigate()
 const {user,setUser}=useAuth()

 const [form,setForm]=useState({...initial})
 const [categories,setCategories]=useState([])
 const [branches,setBranches]=useState([])
 const [optionsLoading,setOptionsLoading]=useState(true)
 const [optionsError,setOptionsError]=useState('')
 const [reload,setReload]=useState(0)

 const [legal,setLegal]=useState(null)
 const [config,setConfig]=useState(null)
 const [review,setReview]=useState(false)
 const [terms,setTerms]=useState(false)
 const [disclaimer,setDisclaimer]=useState(false)
 const [optIn,setOptIn]=useState(false)

 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')
 const [authOpen,setAuthOpen]=useState(false)
 const [email,setEmail]=useState('')
 const [code,setCode]=useState('')
 const [demoCode,setDemoCode]=useState('')
 const [otpStage,setOtpStage]=useState('email')

 useEffect(()=>{
  api('/legal/documents').then(setLegal)
   .catch(e=>setError(e.message))
  api('/config/public').then(setConfig)
   .catch(e=>setError(e.message))
 },[])

 useEffect(()=>{
  let active=true

  setCategories([])
  setBranches([])
  setOptionsLoading(true)
  setOptionsError('')

  api('/predictions/simple/options?exam='+form.exam)
   .then(value=>{
    if(!active)return
    setCategories(value.categories||[])
   })
   .catch(e=>{if(active)setOptionsError(e.message)})
   .finally(()=>{if(active)setOptionsLoading(false)})

  return ()=>{active=false}
 },[form.exam,reload])

 useEffect(()=>{
  if(!form.category)return

  let active=true

  setBranches([])
  setOptionsLoading(true)
  setOptionsError('')

  api('/predictions/simple/options?exam='+form.exam+
   '&category='+encodeURIComponent(form.category))
   .then(value=>{
    if(active)setBranches(value.branches||[])
   })
   .catch(e=>{if(active)setOptionsError(e.message)})
   .finally(()=>{if(active)setOptionsLoading(false)})

  return ()=>{active=false}
 },[form.exam,form.category,reload])

 const price=config?.price_inr

 const update=(key,value)=>{
  setError('')
  setReview(false)
  setTerms(false)
  setDisclaimer(false)

  setForm(old=>{
   if(key==='exam'){
    return {...old,exam:value,category:'',branch:''}
   }
   if(key==='category'){
    return {...old,category:value,branch:''}
   }
   return {...old,[key]:value}
  })
 }

 const valid=
  validRank(form.rank,form.exam)&&
  categories.includes(form.category)&&
  branches.some(item=>item.value===form.branch)&&
  !optionsLoading&&!optionsError

 const payload=()=>({
  exam:form.exam,
  rank:String(form.rank),
  category:form.category,
  branch:form.branch
 })

 async function reviewDetails(event){

  event.preventDefault()

  if(!valid||busy)return

  setBusy(true)
  setError('')

  try{

   const coverage=await api('/predictions/simple/coverage',{
    method:'POST',
    body:payload()
   })

   if(!coverage.can_continue){
    throw Error(
     coverage.notice||
     'No usable admission evidence matches these details.'
    )
   }

   setReview(true)

  }catch(e){
   setError(e.message)
  }finally{
   setBusy(false)
  }
 }

 async function createDraft(){

  if(!terms||!disclaimer||
   !legal?.documents?.terms||
   !legal?.documents?.privacy){
   throw Error('Accept both required acknowledgments.')
  }

  const draft=await api('/predictions/simple/draft',{
   method:'POST',
   body:payload()
  })

  await api('/legal/acceptances',{
   method:'POST',
   body:{
    prediction_id:draft.id,
    terms_version:legal.documents.terms.version,
    privacy_version:legal.documents.privacy.version,
    terms_accepted:true,
    disclaimer_ack:true,
    optional_email_opt_in:optIn,
    source_screen:'predict/review',
    locale:'en-IN'
   }
  })

  sessionStorage.setItem(
   'eduguide_pending_prediction',draft.id
  )

  navigate('/checkout/'+draft.id)
 }

 async function begin(){

  if(busy||!valid||!review||
   !terms||!disclaimer)return

  if(!user){
   setError('')
   setAuthOpen(true)
   setOtpStage('email')
   return
  }

  setBusy(true)
  setError('')

  try{
   await createDraft()
  }catch(e){
   setError(e.message)
  }finally{
   setBusy(false)
  }
 }

 async function verifyEmail(event){

  event.preventDefault()

  if(busy)return

  setBusy(true)
  setError('')

  try{

   if(otpStage==='email'){

    const result=await api('/auth/otp/request',{
     method:'POST',body:{email}
    })

    setDemoCode(result.demo_code||'')
    setOtpStage('code')

   }else{

    const result=await api('/auth/otp/verify',{
     method:'POST',
     body:{email,code}
    })

    setUser(result.user)
    setAuthOpen(false)

    await createDraft()
   }

  }catch(e){
   setError(e.message)
  }finally{
   setBusy(false)
  }
 }

 return <><Header simple/>
  <main className="journey-bg eg-simple-admission">
   <div className="eg-admission-shell">

    <Link to="/college-intelligence" className="back-link">
     <ArrowLeft size={16}/> College Intelligence
    </Link>

    <header className="eg-admission-heading">
     <div className="eg-icon-tile">
      <GraduationCap size={28} strokeWidth={1.8}/>
     </div>
     <div className="eg-admission-heading-copy">
      <span className="eyebrow">COLLEGE INTELLIGENCE</span>
      <h1>Find your ideal college.</h1>
      <p>Four details. Personalized admission guidance.</p>
     </div>
    </header>

    <section className="eg-admission-card">

     {!review?<form onSubmit={reviewDetails}>

      <div className="eg-admission-section">
       <label id="exam-label" className="eg-form-label">
        <GraduationCap size={18}/> Entrance examination
       </label>
       <div className="eg-exam-grid"
        role="group" aria-labelledby="exam-label">

        {['KCET','COMEDK'].map(exam=>
         <button type="button" key={exam}
          aria-pressed={form.exam===exam}
          className={'eg-exam-option '+(
           form.exam===exam?'selected':''
          )}
          onClick={()=>update('exam',exam)}>

          <div>
           <strong>{exam}</strong>
           <small>{exam==='KCET'
            ?'Karnataka CET'
            :'COMEDK UGET'}</small>
          </div>

          {form.exam===exam&&<Check size={20}/>}
         </button>)}

       </div>
      </div>

      <div className="eg-admission-grid">

       <div className="eg-admission-field">

        <label htmlFor="student-rank"
         className="eg-form-label">
         <Hash size={18}/> Your rank
        </label>

        <input
         id="student-rank"
         className="input"
         required
         type="text"
         inputMode={form.exam==='KCET'
          ?'decimal':'numeric'}
         placeholder="e.g. 15000"
         value={form.rank}
         onChange={e=>update('rank',e.target.value)}
         aria-invalid={Boolean(form.rank&&
          !validRank(form.rank,form.exam))}
        />

        {form.rank&&!validRank(form.rank,form.exam)&&
         <small className="eg-field-error">
          Enter a valid {form.exam} rank.
         </small>}

       </div>

       <div className="eg-admission-field">

        <label htmlFor="student-category"
         className="eg-form-label">
         <Users size={18}/> Reservation category
        </label>

        <select
         id="student-category"
         required
         className="input select"
         value={form.category}
         disabled={!categories.length}
         onChange={e=>update('category',e.target.value)}
        >
         <option value="">Select your category</option>

         {categories.map(category=>
          <option key={category} value={category}>
           {category}
          </option>)}

        </select>

       </div>
      </div>

      <div className="eg-admission-section">

       <label htmlFor="student-branch"
        className="eg-form-label">
        <BookOpen size={18}/> Preferred engineering branch
       </label>

       <select
        id="student-branch"
        required
        className="input select"
        value={form.branch}
        disabled={!form.category||optionsLoading||
         !branches.length}
        onChange={e=>update('branch',e.target.value)}
       >

        <option value="">
         {!form.category?'Select category first':
          optionsLoading?'Loading branches...':
          'Select your engineering branch'}
        </option>

        {branches.map(branch=>
         <option key={branch.value} value={branch.value}>
          {branch.label}
         </option>)}

       </select>

       <p className="eg-field-note">
        Not sure which branch to choose?
        {' '}<Link to="/career-intelligence">
         Explore free Career Intelligence
        </Link>.
       </p>

      </div>

      {optionsLoading&&<StatePanel loading
       title="Loading available admission options"/>}

      {optionsError&&<>
       <StatePanel error title="Admission options unavailable"
        description={optionsError}/>
       <Button variant="outline" onClick={()=>{
        setForm(old=>({...old,category:'',branch:''}))
        setReload(old=>old+1)
       }}>
        Retry
       </Button>
      </>}

      {!optionsLoading&&!optionsError&&
       form.category&&!branches.length&&
       <StatePanel
        title="No matching branches available"
        description="Usable evidence is not available for this exact category."
       />}

      <div className="eg-admission-notice">
       <Info size={19}/>
       <p>
        EduGuide automatically selects applicable historical
        admission evidence. Recommendations are not an
        admission guarantee.
       </p>
      </div>

      {error&&<StatePanel error title="Unable to continue"
       description={error}/>}

      <div className="eg-admission-action">
       <div>
        <small>Personalized report</small>
        <strong>{price==null?'See checkout':rupees(price)}</strong>
       </div>

       <Button type="submit" loading={busy}
        disabled={!valid||busy}>
        Review and continue <ArrowRight size={18}/>
       </Button>
      </div>

     </form>:<>

      <button className="text-button"
       disabled={busy}
       onClick={()=>{
        setReview(false)
        setTerms(false)
        setDisclaimer(false)
        setError('')
       }}>
       <ArrowLeft size={15}/> Edit admission details
      </button>

      <h2 className="eg-review-title">
       Confirm your details
      </h2>

      <div className="review-list">
       {[
        ['Examination',form.exam],
        ['Rank',formatRank(form.rank)],
        ['Category',form.category],
        ['Engineering branch',form.branch]
       ].map(([label,value])=>
        <div className="review-row" key={label}>
         <span>{label}</span>
         <strong>{value}</strong>
        </div>)}
      </div>

      <section className="consent-panel">

       <h3>Before you continue</h3>

       {legal?.legal_review_required&&
        <p className="legal-draft-banner">
         Development preview. Legal policies require
         approval before live payments.
        </p>}

       <label className="consent-option">
        <input type="checkbox" checked={terms}
         onChange={e=>setTerms(e.target.checked)}/>
        <span>
         I agree to the <Link to="/legal/terms"
          target="_blank" rel="noopener noreferrer">
          Terms of Service</Link> and acknowledge the
         {' '}<Link to="/legal/privacy"
          target="_blank" rel="noopener noreferrer">
          Privacy Notice</Link>. <b>(Required)</b>
        </span>
       </label>

       <label className="consent-option">
        <input type="checkbox" checked={disclaimer}
         onChange={e=>setDisclaimer(e.target.checked)}/>
        <span>
         I understand that recommendations do not guarantee
         admission or seat allotment.
         {' '}<Link to="/legal/disclaimer"
          target="_blank" rel="noopener noreferrer">
          Read the disclaimer</Link>. <b>(Required)</b>
        </span>
       </label>

       <label className="consent-option">
        <input type="checkbox" checked={optIn}
         onChange={e=>setOptIn(e.target.checked)}/>
        <span>
         Send me optional counselling and product updates.
        </span>
       </label>

      </section>

      {!legal?.documents&&
       <StatePanel error title="Legal documents unavailable"/>}

      {error&&!authOpen&&
       <StatePanel error title="Unable to continue"
        description={error}/>}

      <div className="eg-admission-action">

       <div>
        <small>One personalized report</small>
        <strong>{price==null?'See checkout':rupees(price)}</strong>
       </div>

       <Button loading={busy}
        disabled={!terms||!disclaimer||
         !legal?.documents||!valid||busy}
        onClick={begin}>
        Continue to checkout <LockKeyhole size={17}/>
       </Button>

      </div>
     </>}

    </section>

    <div className="eg-admission-trust">
     <span><ShieldCheck size={16}/> Secure checkout</span>
     <span><LockKeyhole size={16}/> Private report</span>
     <span><BookOpen size={16}/> Evidence-led guidance</span>
    </div>

    <p className="eg-field-note">
     <Link to="/guide">How to use EduGuide</Link>
     {' | '}
     <Link to="/legal/privacy">Privacy Notice</Link>
    </p>

   </div>
  </main>

  <Modal open={authOpen}
   onClose={()=>{if(!busy)setAuthOpen(false)}}
   title="Verify your email">

   <div className="auth-modal">

    <div className="auth-emblem"><Mail size={25}/></div>

    <h2>{otpStage==='email'
     ?'Save your report'
     :'Enter verification code'}</h2>

    <form onSubmit={verifyEmail}>

     {otpStage==='email'?<>

      <label htmlFor="otp-email">Email address</label>

      <input id="otp-email"
       type="email" required className="input"
       autoFocus
       value={email}
       onChange={e=>setEmail(e.target.value)}
       placeholder="you@example.com"/>

     </>:<>

      <label htmlFor="otp-code">Six-digit code</label>

      <input id="otp-code"
       className="input otp-input"
       required pattern="[0-9]{6}"
       inputMode="numeric" maxLength={6}
       value={code}
       onChange={e=>setCode(
        e.target.value.replace(/\D/g,'')
       )}/>

      {demoCode&&
       <div className="demo-otp">
        Demo code: {demoCode}
        {' '}<button type="button"
         onClick={()=>setCode(demoCode)}>
         Use code
        </button>
       </div>}

     </>}

     <Button type="submit" loading={busy}
      className="w-full"
      disabled={busy||
       (otpStage==='code'&&code.length!==6)}>
      {otpStage==='email'
       ?'Send verification code':'Verify and continue'}
      <ArrowRight size={17}/>
     </Button>

    </form>

    {otpStage==='code'&&
     <button className="text-button"
      onClick={()=>{
       setOtpStage('email')
       setCode('')
       setError('')
      }}>
      Change email
     </button>}

    {error&&<StatePanel error
     title="Verification unavailable"
     description={error}/>}

    <SecureNote/>

   </div>
  </Modal>
 </>
}
'''


# ==========================================
# 6. Professional responsive form stylesheet
# ==========================================

name = "frontend/src/styles/professional-v2.css"
source = read(name)

source += r'''

/* Simplified admission form V3 */

.eg-simple-admission{
 padding:40px 0 64px;
 min-height:85vh;
}

.eg-admission-shell{
 width:min(760px,calc(100% - 40px));
 margin:0 auto;
}

.eg-admission-heading{
 display:flex;
 align-items:center;
 gap:20px;
 margin:28px 0;
}

.eg-admission-heading-copy{
 min-width:0;
}

.eg-admission-heading h1{
 font-size:clamp(27px,4vw,40px);
 letter-spacing:-.045em;
 line-height:1.2;
 margin:6px 0 8px;
}

.eg-admission-heading p{
 color:var(--eg-muted);
 margin:0;
 font-size:14px;
}

.eg-admission-card{
 background:white;
 border:1px solid var(--eg-border);
 border-radius:20px;
 padding:32px;
 box-shadow:var(--eg-shadow);
}

.eg-admission-section{
 margin-bottom:26px;
}

.eg-form-label{
 display:flex;
 align-items:center;
 gap:9px;
 color:var(--eg-text);
 font-size:14px;
 font-weight:700;
 margin-bottom:12px;
}

.eg-form-label svg{
 color:var(--eg-primary);
 flex:none;
 stroke-width:1.8;
}

.eg-exam-grid,.eg-admission-grid{
 display:grid;
 grid-template-columns:repeat(2,minmax(0,1fr));
 gap:16px;
}

.eg-exam-option{
 display:flex;
 align-items:center;
 justify-content:space-between;
 text-align:left;
 gap:12px;
 padding:18px;
 border-radius:12px;
 background:var(--eg-background);
 border:1px solid var(--eg-border);
 color:var(--eg-text);
 cursor:pointer;
 min-width:0;
}

.eg-exam-option.selected{
 border-color:var(--eg-primary);
 background:#eaf6ef;
 color:var(--eg-primary-dark);
 box-shadow:0 0 0 1px var(--eg-primary);
}

.eg-exam-option strong{
 display:block;
 font-size:16px;
}

.eg-exam-option small{
 display:block;
 color:var(--eg-muted);
 font-size:12px;
 margin-top:5px;
}

.eg-admission-grid{
 margin-bottom:26px;
 align-items:start;
}

.eg-admission-field{
 min-width:0;
}

.eg-admission-card .input{
 width:100%;
 min-width:0;
 min-height:50px;
 font-size:14px;
 border-radius:10px;
}

.eg-field-note{
 font-size:12px;
 color:var(--eg-muted);
 line-height:1.7;
 margin:12px 0 0;
}

.eg-field-note a{
 color:var(--eg-primary);
 text-decoration:underline;
}

.eg-field-error{
 display:block;
 margin-top:7px;
 color:#b42318;
 font-size:12px;
}

.eg-admission-notice{
 display:flex;
 align-items:flex-start;
 gap:12px;
 padding:16px;
 border:1px solid #dce8e0;
 border-radius:10px;
 background:#f4f8f5;
 color:var(--eg-primary-dark);
}

.eg-admission-notice svg{
 flex:none;
 margin-top:2px;
}

.eg-admission-notice p{
 margin:0;
 font-size:13px;
 line-height:1.6;
}

.eg-admission-action{
 display:flex;
 align-items:center;
 justify-content:space-between;
 gap:18px;
 border-top:1px solid var(--eg-border);
 margin-top:26px;
 padding-top:24px;
}

.eg-admission-action small{
 display:block;
 font-size:12px;
 color:var(--eg-muted);
}

.eg-admission-action strong{
 display:block;
 color:var(--eg-primary);
 font-size:25px;
 margin-top:5px;
}

.eg-admission-trust{
 display:flex;
 align-items:center;
 justify-content:center;
 flex-wrap:wrap;
 gap:20px;
 margin-top:20px;
}

.eg-admission-trust span{
 display:flex;
 align-items:center;
 gap:7px;
 font-size:12px;
 color:var(--eg-muted);
}

.eg-admission-trust svg{
 color:var(--eg-primary);
}

.eg-review-title{
 font-size:25px;
 margin:20px 0;
}

.eg-admission-card .review-row strong{
 text-align:right;
 overflow-wrap:anywhere;
 max-width:65%;
}

.eg-admission-card button:focus-visible,
.eg-admission-card input:focus-visible,
.eg-admission-card select:focus-visible,
.eg-admission-card a:focus-visible{
 outline:3px solid #86c7a5;
 outline-offset:3px;
}

@media(max-width:600px){

 .eg-simple-admission{
  padding:20px 0 40px;
 }

 .eg-admission-shell{
  width:calc(100% - 32px);
 }

 .eg-admission-card{
  padding:20px;
 }

 .eg-admission-heading{
  align-items:flex-start;
  gap:12px;
 }

 .eg-admission-heading>.eg-icon-tile{
  width:42px;
  height:42px;
 }

 .eg-admission-grid{
  grid-template-columns:minmax(0,1fr);
 }

 .eg-exam-grid{
  gap:10px;
 }

 .eg-exam-option{
  padding:12px;
 }

 .eg-admission-action{
  flex-direction:column;
  align-items:stretch;
 }

 .eg-admission-action>.btn{
  width:100%;
  white-space:normal;
 }

 .eg-admission-trust{
  gap:12px;
 }
}
'''

changes[name] = source


# ==========================================
# 7. Update related public UI wording
# ==========================================

name = "frontend/src/pages/Home.jsx"
source = read(name)

source = replace(
    source,
    "Rank, category, quota and counselling reference.",
    "Choose your examination and enter your exact rank."
)

source = replace(
    source,
    "Select engineering interests and preferred location.",
    "Select your reservation category and engineering branch."
)

source = replace(
    source,
    "your exact rank and engineering interests.",
    "your exact rank and preferred engineering branch."
)

changes[name] = source


name = "frontend/src/pages/Reports.jsx"
source = read(name)

source = replace(
    source,
    "{report.location}</p>",
    "{result.selected_branch||report.location}</p>"
)

source = replace(
    source,
    "<p>Sorted by historical cutoff fit and your selected interests.</p>",
    """<p>{result.selected_branch
      ?'Matching your selected branch: '+result.selected_branch
      :'Sorted by historical cutoff fit and selected interests.'}</p>"""
)

changes[name] = source


# ==========================================
# 8. Validate and transactionally install
# ==========================================

manifest = {}

for name, source in changes.items():

    if name.endswith(".py"):
        compile(source, name, "exec")

    path = root / name

    before = (
        path.read_bytes()
        if path.exists() else None
    )

    after = source.encode("utf-8")

    if before is not None:

        target = backup / name
        target.parent.mkdir(
            parents=True, exist_ok=True
        )

        target.write_bytes(before)

    manifest[name] = {
        "before": sha(before) if before is not None else None,
        "after": sha(after)
    }

manifest_path.write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

for name, source in changes.items():

    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(source.encode("utf-8"))

    print("PATCHED:", name)

print("FOUR_FIELD_ADMISSION_SOURCE: PASS")
print("AUTOMATIC_SCOPE_INTELLIGENCE: IMPLEMENTED")
print("LEGACY_PDF_RENDERERS_PRESERVED: PASS")
print("DATABASE_MIGRATION_REQUIRED: NO")
