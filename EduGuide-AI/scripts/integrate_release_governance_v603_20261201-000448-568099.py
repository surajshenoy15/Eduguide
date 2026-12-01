import sys
import json
import hashlib
import subprocess

from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
mode, api = sys.argv[3:5]

manifest = out / "manifest.json"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def load(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )

def save(path, value):
    path.write_text(
        json.dumps(
            value,
            indent=2,
            ensure_ascii=False,
            allow_nan=False
        ),
        encoding="utf-8"
    )

if mode == "rollback":

    for name, entry in load(manifest).items():

        path = root / name

        actual = (
            sha(path.read_bytes())
            if path.exists() else None
        )

        if actual == entry["before"]:
            continue

        assert actual == entry["after"], name

        if entry["before"] is None:
            path.unlink()
        else:
            path.write_bytes(
                (out / "backups" / name).read_bytes()
            )

    print("ROLLBACK: PASS")
    sys.exit(0)

# ==========================================
# 1. Verify isolated staging runtime
# ==========================================

info = json.loads(
    subprocess.check_output(
        ["docker", "inspect", api],
        encoding="utf-8"
    )
)[0]

env = dict(
    entry.split("=", 1)
    for entry in info["Config"]["Env"]
    if "=" in entry
)

for key, expected in {
    "ENVIRONMENT": "staging",
    "ADMISSION_MODE": "real",
    "CAREER_INTELLIGENCE_MODE": "live",
    "PAYMENT_MODE": "simulation",
    "EMAIL_MODE": "simulation",
    "ALLOW_SYNTHETIC_DATA": "false"
}.items():

    assert env.get(key) == expected, key

db = urlsplit(env["DATABASE_URL"])

assert db.hostname == "eduguide-candidate-db"
assert db.username == "candidate_test"
assert db.path == "/candidate_admission_test"
assert info["State"]["Running"]

print("ISOLATED_RUNTIME: PASS")

changes = {}

base = "backend/app/features/admissions/"

def read(name):

    return (root / name).read_text(
        encoding="utf-8-sig"
    )

def create(name, source):

    assert not (root / name).exists(), name

    changes[name] = source

def replace(source, old, new):

    assert source.count(old) == 1, old

    return source.replace(old, new)

# ==========================================
# 2. Version-bound release review service
# ==========================================

create(base + "release_governance.py", r'''
"""Version-bound admission release preparation.

Review actions are not publication authorizations.
"""

import json
import hashlib

from typing import Literal

from fastapi import (
    APIRouter, Depends, HTTPException, Response
)

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import admin_user, super_admin

from app.core.models import (
    AdmissionSource, DataImport, AuditLog, User
)

from .automatic_identity import validate

VERSION = "release-governance-v603"

STAGE_ACTION = "stage_cutoff_pdf_v1"

REVIEW_ACTION = "admission_release_review_v603"

router = APIRouter(
    prefix="/admin/data",
    tags=["Admission release governance"],
    dependencies=[Depends(admin_user)]
)


def digest(value):

    raw = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":")
    ).encode("utf-8")

    return hashlib.sha256(raw).hexdigest()


def require_staging():

    if not get_settings().real_staging:

        raise HTTPException(
            503, "Release governance unavailable"
        )


def source_record(db, source_id, lock=False):

    statement = select(
        AdmissionSource
    ).where(
        AdmissionSource.id == source_id
    )

    if lock:
        statement = statement.with_for_update()

    source = db.scalar(statement)

    if source is None:
        raise HTTPException(404, "PDF source not found")

    batch = db.get(
        DataImport, source.import_id
    )

    audits = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.resource == source_id,
            AuditLog.action == STAGE_ACTION
        )
        .limit(2)
    ).all()

    if batch is None or len(audits) != 1:

        raise HTTPException(
            409, "Unique PDF ingestion evidence required"
        )

    if source.is_current or source.status not in (
        "pdf_candidate", "pdf_needs_review"
    ):

        raise HTTPException(
            409, "Only unpublished staged PDFs supported"
        )

    return source, batch, audits[0]


def snapshot(source, batch, audit):

    details = audit.details

    if not isinstance(batch.rows, list):

        raise HTTPException(
            409, "Invalid extracted records"
        )

    try:

        identity = validate(
            batch.rows,
            details
        )

        rows_hash = digest(batch.rows)

        ingestion_hash = digest(details)

        evidence_version = digest({
            "governance_version": VERSION,
            "source_id": source.id,
            "document_sha256": source.upload_sha256,
            "rows_sha256": rows_hash,
            "ingestion_sha256": ingestion_hash,
            "registry_sha256": identity["registry_sha256"]
        })

    except (OSError, ValueError, TypeError, KeyError):

        raise HTTPException(
            503, "Validation evidence unavailable"
        )

    blockers = []

    expected = (
        source.exam,
        source.year,
        source.round,
        source.quota,
        source.upload_sha256
    )

    observed = (
        details.get("exam"),
        details.get("year"),
        "Round " + str(details.get("round_no")),
        details.get("quota"),
        details.get("pdf_sha256")
    )

    if (
        expected != observed
        or source.document_sha256 != source.upload_sha256
    ):
        blockers.append("SOURCE_SCOPE_OR_HASH_MISMATCH")

    independent = details.get(
        "independent_cell_verification", {}
    )

    if (
        details.get("technical_validation") != "PASS"
        or independent.get("status") != "PASS"
        or independent.get("mismatch_count") != 0
        or independent.get("matched_numeric_cells") != len(batch.rows)
        or details.get("records") != len(batch.rows)
    ):
        blockers.append("INDEPENDENT_VALIDATION_REQUIRED")

    if identity["validation_errors"]:
        blockers.append("NUMERIC_OR_SCOPE_EXCEPTIONS")

    if identity["identity_exception_programmes"]:
        blockers.append("PROGRAMME_IDENTITY_EXCEPTIONS")

    stage = details.get("document_stage", "")

    if stage != "POST_ROUND_ALLOTMENT":
        blockers.append("DOCUMENT_FINALITY_REVIEW_REQUIRED")

    unresolved_issues = sorted(
        set(details.get("issues") or [])
        | set(batch.errors or [])
    )

    unresolved_issues = [
        value for value in unresolved_issues
        if value not in (
            "IDENTITY_RELEASE_AUTHORIZATION_REQUIRED",
            "AUTOMATIC_IDENTITY_REVIEW_REQUIRED"
        )
    ]

    if unresolved_issues:
        blockers.append("INGESTION_EXCEPTIONS_REQUIRE_REVIEW")

    # Historical hash matching is not equivalent
    # to fresh verification of an official remote source.

    blockers.extend([
        "OFFICIAL_SOURCE_AUTHORIZATION_REQUIRED",
        "PRODUCTION_RELEASE_NOT_AUTHORIZED"
    ])

    return {
        "version": VERSION,
        "source_id": source.id,
        "filename": batch.filename,

        "scope": {
            "exam": source.exam,
            "year": source.year,
            "round": source.round,
            "quota": source.quota
        },

        "document_stage": stage,
        "document_sha256": source.upload_sha256,
        "rows_sha256": rows_hash,
        "ingestion_sha256": ingestion_hash,
        "registry_sha256": identity["registry_sha256"],

        "version_fingerprint": evidence_version,

        "records": len(batch.rows),
        "identity_status": identity["status"],
        "identity_exception_programmes":
            identity["identity_exception_programmes"],

        "validation_errors":
            identity["validation_errors"],

        "identity_review_examples":
            identity["identity_review_examples"],

        "unresolved_ingestion_issues":
            unresolved_issues,

        "blockers": blockers,
        "source_authorized": False,
        "publication_enabled": False,
        "production_approved": False,
        "student_predictions_updated": False
    }


def review_history(db, source_id, fingerprint):

    events = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.resource == source_id,
            AuditLog.action == REVIEW_ACTION
        )
        .order_by(
            AuditLog.created_at.desc(),
            AuditLog.id.desc()
        )
        .limit(100)
    ).all()

    return [
        {
            "id": event.id,
            "decision": event.details["decision"],
            "notes": event.details["notes"],
            "created_at": event.created_at.isoformat(),
            "version_fingerprint":
                event.details["version_fingerprint"],

            "matches_current_version": (
                event.details["version_fingerprint"]
                == fingerprint
            ),

            "production_approved": False
        }
        for event in events
    ]


@router.get(
    "/pdf-imports/{source_id}/release-review"
)
def release_review(
    source_id: str,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    require_staging()

    response.headers["Cache-Control"] = "no-store"

    source, batch, audit = source_record(
        db, source_id
    )

    result = snapshot(
        source, batch, audit
    )

    versions = db.scalars(
        select(AdmissionSource)
        .where(
            AdmissionSource.exam == source.exam,
            AdmissionSource.year == source.year,
            AdmissionSource.round == source.round,
            AdmissionSource.quota == source.quota
        )
        .order_by(
            AdmissionSource.created_at.desc()
        )
        .limit(100)
    ).all()

    result["source_versions"] = [
        {
            "id": row.id,
            "document_sha256": row.upload_sha256,
            "status": row.status,
            "is_current": row.is_current,
            "created_at": row.created_at.isoformat()
        }
        for row in versions
    ]

    result["review_history"] = review_history(
        db,
        source_id,
        result["version_fingerprint"]
    )

    result["can_record_review"] = (
        user.role == "super_admin"
    )

    return result


class ReviewDecision(BaseModel):

    version_fingerprint: str = Field(
        pattern=r"^[a-f0-9]{64}$"
    )

    decision: Literal[
        "HOLD",
        "REQUEST_RELEASE_REVIEW"
    ]

    notes: str = Field(
        min_length=20,
        max_length=2000
    )


@router.post(
    "/pdf-imports/{source_id}/release-review",
    status_code=201
)
def record_review(
    source_id: str,
    body: ReviewDecision,
    db: Session = Depends(get_db),
    user: User = Depends(super_admin)
):

    require_staging()

    source, batch, audit = source_record(
        db, source_id, lock=True
    )

    result = snapshot(
        source, batch, audit
    )

    if (
        body.version_fingerprint
        != result["version_fingerprint"]
    ):

        raise HTTPException(
            409,
            "Evidence version changed; refresh the review"
        )

    notes = body.notes.strip()

    if len(notes) < 20:

        raise HTTPException(
            422,
            "Provide meaningful review notes"
        )

    event = AuditLog(
        actor_id=user.id,
        action=REVIEW_ACTION,
        resource=source_id,
        details={
            "decision": body.decision,
            "notes": notes,
            "version_fingerprint":
                result["version_fingerprint"],
            "document_sha256":
                result["document_sha256"],
            "rows_sha256":
                result["rows_sha256"],
            "blockers": result["blockers"],
            "production_approved": False,
            "publication_enabled": False
        }
    )

    db.add(event)
    db.commit()
    db.refresh(event)

    # No AdmissionSource or AdmissionCutoff
    # records are changed by this operation.

    return {
        "review_id": event.id,
        "decision": body.decision,
        "version_fingerprint":
            result["version_fingerprint"],
        "production_approved": False,
        "publication_enabled": False,
        "student_predictions_updated": False
    }
''')

# ==========================================
# 3. Register protected review routes
# ==========================================

name = base + "pdf_routes.py"
source = read(name)

assert "release_governance_router" not in source

changes[name] = source + '''

# V6.0.3: Version-bound release review.

from .release_governance import (
    router as release_governance_router
)

# This existing router already has /admin/data as
# its prefix. Register child routes without duplicating it.

release_governance_router.prefix = ""

for release_route in release_governance_router.routes:
    assert release_route.path.startswith("/admin/data/")
    release_route.path = release_route.path.removeprefix(
        "/admin/data"
    )

router.include_router(release_governance_router)
'''

# ==========================================
# 4. Close legacy unauthorized PDF forecast path
# ==========================================

name = (
    "backend/app/features/predictions/"
    "dynamic_forecast.py"
)

source = read(name)

anchor = (
    "    # Read newly uploaded, "
    "independently checked PDF data."
)

assert source.count(anchor) == 1

start = source.index(anchor)

end = source.index(
    "    return versions, excluded",
    start
)

replacement = '''    # V6.0.3 release governance.
    # Staged uploads are not authorized forecast evidence.
    # Keep the existing historical candidate inventory
    # separate from unapproved administrator uploads.

    staged = db.execute(
        select(
            AdmissionSource.id,
            AdmissionSource.year,
            AdmissionSource.round
        )
        .where(
            AdmissionSource.exam == exam,
            AdmissionSource.quota == quota,
            AdmissionSource.year <= target,
            AdmissionSource.status.in_([
                "pdf_candidate",
                "pdf_needs_review"
            ])
        )
    ).all()

    for source_id, source_year, source_round in staged:

        try:
            rnd = int(source_round.removeprefix("Round "))
        except (ValueError, AttributeError):
            continue

        if eligible_period(
            source_year, rnd, target, as_of
        ):

            excluded.append({
                "source": source_id,
                "reason": "PDF_RELEASE_AUTHORIZATION_REQUIRED"
            })

'''

changes[name] = (
    source[:start]
    + replacement
    + source[end:]
)

print("UNAUTHORIZED_PDF_FORECAST_PATH_CLOSED")

# ==========================================
# 5. Existing admin release-review interface
# ==========================================

create(
    "frontend/src/components/PdfReleaseReview.jsx",
    r'''
import React,{useState} from 'react'
import {ShieldCheck,History,LockKeyhole} from 'lucide-react'
import {api} from '../lib/api'

function readable(value){
 return String(value||'').replaceAll('_',' ')
}

export default function PdfReleaseReview({item}){

 const [data,setData]=useState(null)
 const [notes,setNotes]=useState('')
 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')
 const [message,setMessage]=useState('')

 const path='/admin/data/pdf-imports/'+
  encodeURIComponent(item.id)+'/release-review'

 async function inspect(){
  setBusy(true)
  setError('')
  try{
   setData(await api(path))
  }catch(err){
   setError(err.message)
  }finally{
   setBusy(false)
  }
 }

 async function review(decision){

  if(!data||notes.trim().length<20)return

  setBusy(true)
  setError('')
  setMessage('')

  try{

   await api(path,{
    method:'POST',
    body:{
     decision,
     notes:notes.trim(),
     version_fingerprint:data.version_fingerprint
    }
   })

   setNotes('')
   setMessage(
    'Review decision saved. Publication remains disabled.'
   )

   setData(await api(path))

  }catch(err){
   setError(err.message)
  }finally{
   setBusy(false)
  }
 }

 return <section className="admin-panel"
  style={{padding:18,margin:'16px 0'}}>

  <h3><ShieldCheck size={20}/> Release governance</h3>

  <p className="muted">
   Inspect the exact source version and outstanding
   validation requirements before release.
  </p>

  <button type="button"
   className="btn btn-outline btn-sm"
   disabled={busy} onClick={inspect}>
   {busy?'Processing...':
    data?'Refresh evidence version':'Inspect release readiness'}
  </button>

  {error&&<p role="alert">{error}</p>}
  {message&&<p role="status">{message}</p>}

  {data&&<>

   <div className="stats-grid" style={{margin:'16px 0'}}>
    {[
     ['Records',data.records],
     ['Identity exceptions',
      data.identity_exception_programmes],
     ['Release blockers',data.blockers.length]
    ].map(([label,value])=>
     <div className="stat-card" key={label}>
      <span>{label}</span>
      <strong>{value}</strong>
     </div>
    )}
   </div>

   <p><LockKeyhole size={15}/> Publication not authorized</p>

   <h4>Outstanding requirements</h4>

   {data.blockers.map(reason=>
    <p key={reason}>{readable(reason)}</p>
   )}

   <details>
    <summary>Evidence version fingerprints</summary>
    {[
     ['Document',data.document_sha256],
     ['Extracted records',data.rows_sha256],
     ['Historical registry',data.registry_sha256],
     ['Review version',data.version_fingerprint]
    ].map(([label,value])=>
     <div key={label} style={{margin:'12px 0'}}>
      <strong>{label}</strong>
      <p style={{overflowWrap:'anywhere'}}>{value}</p>
     </div>
    )}
   </details>

   <details>
    <summary>
     <History size={16}/> Same-scope source versions
    </summary>
    {data.source_versions.map(row=>
     <div key={row.id} style={{margin:'12px 0'}}>
      <strong>{readable(row.status)}</strong>
      <p>{row.created_at}</p>
      <small style={{overflowWrap:'anywhere'}}>
       {row.document_sha256}
      </small>
     </div>
    )}
   </details>

   {!!data.identity_review_examples?.length&&
    <details>
     <summary>Programme exceptions</summary>
     {data.identity_review_examples.map((row,index)=>
      <div key={index} style={{margin:'12px 0'}}>
       <strong>{row.college_code} — {row.branch}</strong>
       <p>{readable(row.status)}</p>
      </div>
     )}
    </details>}

   {data.can_record_review&&<>

    <label style={{display:'grid',gap:8,margin:'16px 0'}}>
     Review notes
     <textarea className="input"
      rows={4}
      maxLength={2000}
      value={notes}
      placeholder="Record verified findings or outstanding requirements..."
      onChange={e=>setNotes(e.target.value)}/>
    </label>

    <div style={{
     display:'flex',
     flexWrap:'wrap',
     gap:12
    }}>

     <button type="button"
      className="btn btn-outline btn-sm"
      disabled={busy||notes.trim().length<20}
      onClick={()=>review('HOLD')}>
      Record hold
     </button>

     <button type="button"
      className="btn btn-primary btn-sm"
      disabled={busy||notes.trim().length<20}
      onClick={()=>review('REQUEST_RELEASE_REVIEW')}>
      Request release review
     </button>

    </div>

   </>}

   <h4 style={{marginTop:24}}>Review history</h4>

   {!data.review_history.length&&
    <p>No review decisions recorded.</p>}

   {data.review_history.map(event=>
    <article className="admin-panel"
     key={event.id}
     style={{padding:12,margin:'8px 0'}}>
     <strong>{readable(event.decision)}</strong>
     <p>{event.notes}</p>
     <small>
      {event.created_at} — {
       event.matches_current_version
        ?'Current evidence version'
        :'Previous evidence version'
      }
     </small>
    </article>
   )}

   <p className="muted">
    Review decisions do not authorize publication or
    activate student predictions.
   </p>

  </>}

 </section>
}
'''
)

name = (
    "frontend/src/pages/AdminDataIntegrity.jsx"
)

source = read(name)

assert "PdfReleaseReview" not in source

source = (
    "import PdfReleaseReview from "
    "'../components/PdfReleaseReview'\n"
    + source
)

source = replace(
    source,
    "<PdfIdentityReview key={result.id} item={result}/>",
    """<PdfIdentityReview key={result.id} item={result}/>
     <PdfReleaseReview key={'release-'+result.id} item={result}/>"""
)

source = replace(
    source,
    "<PdfIdentityReview item={item}/>",
    """<PdfIdentityReview item={item}/>
         <PdfReleaseReview item={item}/>"""
)

changes[name] = source

# ==========================================
# 6. Backup and install application changes
# ==========================================

records = {}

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

        backup = out / "backups" / name

        backup.parent.mkdir(
            parents=True, exist_ok=True
        )

        backup.write_bytes(before)

    records[name] = {
        "before": sha(before) if before is not None else None,
        "after": sha(after)
    }

save(manifest, records)

for name, source in changes.items():

    (root / name).write_bytes(
        source.encode("utf-8")
    )

    print("UPDATED:", name)

print("RELEASE_GOVERNANCE_SOURCE: PASS")
print("DATABASE_MIGRATION_REQUIRED: NO")
print("PRODUCTION_APPROVED: NO")
