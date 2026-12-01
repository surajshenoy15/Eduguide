import sys
import json
import gzip
import hashlib
import subprocess

from pathlib import Path
from urllib.parse import urlsplit
from datetime import datetime, timezone

root, out = map(Path, sys.argv[1:3])
mode, api = sys.argv[3:5]

root = root.resolve()
manifest = out / "manifest.json"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def save(path, value):
    path.write_text(
        json.dumps(
            value, indent=2,
            ensure_ascii=False,
            allow_nan=False
        ),
        encoding="utf-8"
    )

if mode == "rollback":

    for name, entry in json.loads(
        manifest.read_text(encoding="utf-8")
    ).items():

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
# 1. Verify isolated application runtime
# ==========================================

info = json.loads(
    subprocess.check_output(
        ["docker", "inspect", api],
        encoding="utf-8"
    )
)[0]

env = dict(
    row.split("=", 1)
    for row in info["Config"]["Env"]
    if "=" in row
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

# ==========================================
# 2. Load completed intelligence artifacts
# ==========================================

v = root / "data/verification"

directories = {
    "sources": (
        "source-provenance-v58-"
        "20261130-233945-203288"
    ),
    "comedk": (
        "comedk-identity-v59-"
        "20261130-234435-024475"
    ),
    "kcet": (
        "kcet-identity-v591-"
        "20261130-234847-818826"
    ),
    "models": (
        "admission-ml-v56-final-"
        "20261130-233017-913569"
    ),
    "calibration": (
        "admission-calibration-v57-"
        "20261130-233446-556826"
    )
}

evidence_hashes = {}

def load(group, name):

    path = v / directories[group] / name

    raw = path.read_bytes()

    evidence_hashes[
        path.relative_to(root).as_posix()
    ] = sha(raw)

    return json.loads(
        raw.decode("utf-8-sig")
    )

summaries = {
    group: load(group, "summary.json")
    for group in directories
}

for group, data in summaries.items():

    assert data["production_approved"] is False, group

s = summaries["sources"]
c = summaries["comedk"]
k = summaries["kcet"]
m = summaries["models"]
a = summaries["calibration"]

assert s["pdf_datasets_matched"] == 44
assert s["csv_datasets_verified"] == 44

assert c["records"] == 9724
assert k["records_reconciled"] == 252054

assert m["records_reconciled"] == 261778
assert m["trained_scopes"] == 55
assert a["policies"] == 54

assert c["official_equivalences_authorized"] == 0
assert k["official_equivalences_authorized"] == 0
assert a["interval_release_approved"] is False

queues = {}

def item(title, status, details):

    return {
        "title": title,
        "status": status,
        "details": details,
        "production_approved": False
    }

# ==========================================
# 3. Source review catalogue
# ==========================================

overlay = load(
    "sources", "resolved-source-overlay.json"
)

assert overlay["production_approved"] is False

sources = []

for row in overlay["datasets"]:

    assert row["production_approved"] is False

    sources.append(item(

        row["slot"],

        "SOURCE_AUTHORIZATION_PENDING",

        {
            "exam": row["exam"],
            "year": row["year"],
            "round": row["round"],
            "quota": row["quota"],
            "records": row["records"],
            "document_stage": row["document_stage"],
            "csv_sha256": row["csv_sha256"],
            "pdf_sha256": sorted({
                x["sha256"]
                for x in row["matched_pdf_snapshots"]
            }),
            "official_urls":
                row["recorded_official_urls"],
            "publication_date":
                row["recorded_publication_date"],
            "original_blockers":
                row["original_blockers"],
            "remote_source_reverified": False
        }
    ))

assert len(sources) == 44

assert sum(
    row["details"]["records"]
    for row in sources
) == 261778

queues["sources"] = sources

# ==========================================
# 4. KCET campus and course review queues
# ==========================================

for key, filename, count in (

    (
        "kcet_exact",
        "exact-campus-pairs.json",
        k["exact_campus_pairs"]
    ),

    (
        "kcet_campus_review",
        "campus-name-review-queue.json",
        k["campus_name_review_pairs"]
    ),

    (
        "kcet_ambiguous",
        "ambiguous-campus-pairs.json",
        k["ambiguous_campus_pairs"]
    )
):

    rows = load("kcet", filename)

    assert len(rows) == count

    result = []

    for row in rows:

        assert row["production_approved"] is False

        result.append(item(

            row["college_code"]
            + " | "
            + " - ".join(
                map(str, row["years"])
            ),

            row["status"],

            {
                "college_code": row["college_code"],
                "years": row["years"],
                "affected_records": row["affected_records"],
                "campus_observations": [
                    {
                        "year": x["year"],
                        "names": x["source_names"],
                        "records": x["record_count"],
                        "source_slots": x["source_slots"]
                    }
                    for x in row["observations"]
                ]
            }
        ))

    queues[key] = result

rows = load(
    "kcet",
    "within-year-campus-conflicts.json"
)

assert len(rows) == k["within_year_campus_conflicts"]

queues["kcet_within_year"] = [
    item(
        row["college_code"] + " | " + str(row["year"]),
        "WITHIN_YEAR_CONFLICT",
        {
            "year": row["year"],
            "observations": [
                {
                    "names": x["source_names"],
                    "records": x["record_count"],
                    "source_slots": x["source_slots"]
                }
                for x in row["observations"]
            ]
        }
    )
    for row in rows
]

rows = load(
    "kcet",
    "kea-course-code-candidates.json"
)

assert len(rows) == k["matrix_course_candidates"]

queues["kcet_courses"] = []

for row in rows:

    assert row["production_approved"] is False
    assert row["official_kea_code"] is None

    queues["kcet_courses"].append(item(

        row["college_code"]
        + " | "
        + row["proposed_kea_code"],

        "MATRIX_CODE_CANDIDATE",

        {
            "year": row["year"],
            "proposed_kea_code":
                row["proposed_kea_code"],
            "original_branch_labels":
                row["original_label_variants"],
            "records": row["records"],
            "linked_programmes": len(
                row["linked_internal_programme_ids"]
            ),
            "historical_same_code_candidates": len(
                row["historical_same_code_candidates"]
            ),
            "evidence_scope": row["code_evidence_scope"]
        }
    ))

rows = load("kcet", "kea-course-code-review.json")

assert len(rows) == k["matrix_course_review"]

queues["kcet_course_exceptions"] = [
    item(
        row["college_code"],
        "COURSE_REVIEW_REQUIRED",
        {"blockers": row["blockers"]}
    )
    for row in rows
]

# ==========================================
# 5. COMEDK review queues
# ==========================================

for key, filename, count, status in (

    (
        "comedk_exact",
        "programme-exact-candidates.json",
        c["exact_name_candidates"],
        "EXACT_NAME_CODE_CANDIDATE"
    ),

    (
        "comedk_campus_review",
        "campus-review-queue.json",
        c["campus_review_candidates"],
        "CAMPUS_NAME_REVIEW_REQUIRED"
    ),

    (
        "comedk_conflicts",
        "identity-conflicts.json",
        c["conflicting_groups"],
        "CROSS_YEAR_IDENTITY_CONFLICT"
    )
):

    rows = load("comedk", filename)

    assert len(rows) == count

    result = []

    for row in rows:

        assert row["production_approved"] is False

        result.append(item(

            row["college_code"]
            + " | "
            + row["official_code"],

            status,

            {
                "college_code": row["college_code"],
                "official_course_code":
                    row["official_code"],

                "observations": [
                    {
                        "year": member[0],
                        "college": member[1],
                        "historical_branch_code": member[2],
                        "branch": member[3],
                        "canonical_branch": member[4]
                    }

                    for member in row["members"]
                ]
            }
        ))

    queues[key] = result

# ==========================================
# 6. Forecast model and calibration evidence
# ==========================================

policies = load(
    "calibration",
    "calibration-policies.json"
)

assert len(policies) == 54

queues["calibration"] = []

for row in policies:

    assert row["production_approved"] is False
    assert row["interval_release_approved"] is False

    queues["calibration"].append(item(

        " | ".join(map(str, row["scope"])),

        "EXPERIMENTAL_POLICY_NOT_AUTHORIZED",

        {
            "identity_mode": row["mode"],
            "scope": row["scope"],
            "method": row["method"],
            "selection_n": row["selection_n"],
            "calibration_n": row["calibration_n"],
            "evaluation_2026": row["evaluation_2026"]
        }
    ))

queues["model_evaluation"] = [
    item(
        " | ".join(map(str, row["scope"])),
        (
            "RESEARCH_ONLY"
            if row["evaluated"]
            else "INSUFFICIENT_EVALUATION"
        ),
        row
    )
    for row in m["groups"]
]

bundle = {

    "version": "admin-intelligence-v601",

    "generated_at": datetime.now(
        timezone.utc
    ).isoformat(),

    "records": (
        c["records"]
        + k["records_reconciled"]
    ),

    "programme_identities": 12851,

    "source_datasets": 44,

    "pdf_datasets_matched":
        s["pdf_datasets_matched"],

    "official_equivalences_authorized": 0,

    "production_approved": False,

    "publication_enabled": False,

    "release_blockers": [

        "Official source and publication-stage authorization pending",

        "Cross-year programme and campus equivalences not authorized",

        "KCET HK seat matrix requires review",

        "KCET 2026 Round 2 provisional; Round 3 source absent",

        "Forecast uncertainty coverage below research target"
    ],

    "summaries": summaries,

    "artifact_hashes": evidence_hashes,

    "queues": queues
}

# ==========================================
# 7. Protected application-side APIs
# ==========================================

changes = {}

base = "backend/app/features/admin/"

def create(name, value):

    assert not (root / name).exists(), name

    changes[name] = (
        value.encode("utf-8")
        if isinstance(value, str)
        else value
    )

raw = gzip.compress(

    json.dumps(
        bundle,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":")
    ).encode("utf-8"),

    mtime=0
)

create(
    base + "admission_evidence_v601.json.gz",
    raw
)

create(
    base + "admission_evidence_v601.sha256",
    sha(raw) + "\n"
)

create(base + "admission_intelligence.py", r'''
"""Read-only historical admission evidence workspace."""

import gzip
import json
import hashlib

from pathlib import Path
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.core.security import admin_user
from app.core.config import get_settings

router = APIRouter(
    prefix="/admission-intelligence",
    tags=["Admin admission intelligence"],
    dependencies=[Depends(admin_user)]
)

BASE = Path(__file__).resolve().parent

@lru_cache(maxsize=1)
def load_bundle():

    raw = (
        BASE / "admission_evidence_v601.json.gz"
    ).read_bytes()

    expected = (
        BASE / "admission_evidence_v601.sha256"
    ).read_text(encoding="utf-8").strip()

    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Evidence checksum mismatch")

    data = json.loads(gzip.decompress(raw))

    if (
        data["version"] != "admin-intelligence-v601"
        or data["production_approved"] is not False
        or data["publication_enabled"] is not False
    ):
        raise ValueError("Invalid evidence release state")

    return data

def evidence(response):

    response.headers["Cache-Control"] = "no-store"

    if not get_settings().real_staging:
        raise HTTPException(
            503, "Evidence workspace release review required"
        )

    try:
        return load_bundle()

    except (OSError, ValueError, KeyError):
        raise HTTPException(
            503, "Admission evidence unavailable"
        )

@router.get("/summary")
def summary(response: Response):

    data = evidence(response)

    return {
        "version": data["version"],
        "generated_at": data["generated_at"],
        "records": data["records"],
        "programme_identities": data["programme_identities"],
        "source_datasets": data["source_datasets"],
        "pdf_datasets_matched": data["pdf_datasets_matched"],
        "official_equivalences_authorized":
            data["official_equivalences_authorized"],
        "production_approved": False,
        "publication_enabled": False,
        "release_blockers": data["release_blockers"],
        "queues": {
            key: len(value)
            for key, value in data["queues"].items()
        },
        "forecast": {
            "adaptive_model_scopes":
                data["summaries"]["models"]["trained_scopes"],
            "calibration_policies":
                data["summaries"]["calibration"]["policies"]
        }
    }

@router.get("/review")
def review(
    response: Response,
    queue: str = Query(default="sources", max_length=80),
    query: str = Query(default="", max_length=120),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=20, ge=1, le=100)
):

    data = evidence(response)

    if queue not in data["queues"]:
        raise HTTPException(422, "Unknown review queue")

    needle = query.casefold().strip()

    rows = [
        row for row in data["queues"][queue]
        if not needle
        or needle in json.dumps(
            row, ensure_ascii=False
        ).casefold()
    ]

    return {
        "queue": queue,
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "items": rows[offset:offset+limit],
        "production_approved": False,
        "publication_enabled": False
    }
''')

name = base + "routes.py"

source = (root / name).read_text(encoding="utf-8-sig")

assert "admission_intelligence_router" not in source

changes[name] = (
    source
    + '''

# V6.0.1 protected admission evidence workspace.
from .admission_intelligence import (
    router as admission_intelligence_router
)

router.include_router(admission_intelligence_router)
'''
).encode("utf-8")

# ==========================================
# 8. Existing admin dashboard component
# ==========================================

create(
    "frontend/src/pages/AdminAdmissionIntelligence.jsx",
    r'''
import React,{useEffect,useState} from 'react'
import {Database,ShieldCheck,AlertTriangle,Search,RefreshCcw} from 'lucide-react'
import {api} from '../lib/api'
import './admin-admission-intelligence.css'

const sections=[
 ['sources','Official sources'],
 ['kcet_exact','KCET exact campus candidates'],
 ['kcet_campus_review','KCET campus review'],
 ['kcet_ambiguous','KCET ambiguous campuses'],
 ['kcet_within_year','KCET within-year conflicts'],
 ['kcet_courses','KCET course-code candidates'],
 ['kcet_course_exceptions','KCET course exceptions'],
 ['comedk_exact','COMEDK exact candidates'],
 ['comedk_campus_review','COMEDK campus review'],
 ['comedk_conflicts','COMEDK identity conflicts'],
 ['model_evaluation','Model evaluation'],
 ['calibration','Calibration policies']
]

export default function AdminAdmissionIntelligence(){

 const [summary,setSummary]=useState(null)
 const [queue,setQueue]=useState('sources')
 const [query,setQuery]=useState('')
 const [page,setPage]=useState(0)
 const [data,setData]=useState(null)
 const [reload,setReload]=useState(0)
 const [summaryError,setSummaryError]=useState('')
 const [reviewError,setReviewError]=useState('')
 const [loading,setLoading]=useState(true)

 const limit=20

 useEffect(()=>{
  let active=true
  setSummaryError('')

  api('/admin/admission-intelligence/summary')
   .then(value=>{
    if(active)setSummary(value)
   })
   .catch(err=>{
    if(active)setSummaryError(err.message)
   })

  return ()=>{active=false}
 },[reload])

 useEffect(()=>{
  let active=true
  setLoading(true)
  setReviewError('')
  setData(null)

  const params=new URLSearchParams({
   queue,query,limit:String(limit),
   offset:String(page*limit)
  })

  const timer=setTimeout(()=>{
   api('/admin/admission-intelligence/review?'+params)
    .then(value=>{
     if(active)setData(value)
    })
    .catch(err=>{
     if(active)setReviewError(err.message)
    })
    .finally(()=>{
     if(active)setLoading(false)
    })
  },200)

  return ()=>{
   active=false
   clearTimeout(timer)
  }
 },[queue,query,page,reload])

 function selectQueue(value){
  setQueue(value)
  setPage(0)
  setQuery('')
 }

 return <div className="ai-admin">

  <section className="admin-panel ai-admin-header">
   <div>
    <span className="eyebrow">
     <ShieldCheck size={16}/> ADMISSION DATA GOVERNANCE
    </span>
    <h2>Admission Intelligence</h2>
    <p>Historical source evidence, programme identities and prediction evaluation.</p>
   </div>

   <button className="btn btn-outline"
    onClick={()=>setReload(x=>x+1)}>
    <RefreshCcw size={16}/> Refresh
   </button>
  </section>

  {summaryError&&<p role="alert">{summaryError}</p>}

  {summary&&<>

   <div className="stats-grid">
    {[
     ['Historical records',summary.records],
     ['Programme identities',summary.programme_identities],
     ['Matched PDF datasets',
      `${summary.pdf_datasets_matched}/${summary.source_datasets}`],
     ['Authorized equivalences',
      summary.official_equivalences_authorized]
    ].map(([label,value])=>
     <div className="stat-card" key={label}>
      <Database size={20}/>
      <span>{label}</span>
      <strong>
       {typeof value==='number'
        ?value.toLocaleString('en-IN'):value}
      </strong>
     </div>
    )}
   </div>

   <section className="admin-panel ai-admin-blockers">
    <h3><AlertTriangle size={20}/> Release blockers</h3>

    {summary.release_blockers.map(reason=>
     <p key={reason}>{reason}</p>
    )}

    <small>
     Evidence snapshot: {new Date(
      summary.generated_at
     ).toLocaleString()}
    </small>

    <p>
     Publication is disabled in this workspace.
     Review candidates are not approved programme identities.
    </p>
   </section>
  </>}

  <section className="admin-panel ai-admin-review">

   <h3>Evidence and exception review</h3>

   <div className="ai-admin-filters">
    <label>
     Review queue
     <select className="input" value={queue}
      onChange={e=>selectQueue(e.target.value)}>
      {sections.map(([key,label])=>
       <option value={key} key={key}>
        {label}{summary?` (${summary.queues[key]||0})`:''}
       </option>
      )}
     </select>
    </label>

    <label>
     Search records
     <div className="ai-admin-search">
      <Search size={16}/>
      <input value={query}
       placeholder="College code, year, branch..."
       onChange={e=>{
        setQuery(e.target.value)
        setPage(0)
       }}/>
     </div>
    </label>
   </div>

   {reviewError?<p role="alert">{reviewError}</p>
    :loading?<p role="status">Loading evidence...</p>
    :<>

     <p>{data?.total||0} matching review records</p>

     {!data?.items?.length&&
      <p>No records in this review selection.</p>}

     {(data?.items||[]).map((row,index)=>
      <details
       className="ai-admin-record"
       key={`${queue}-${page}-${index}`}>

       <summary>
        <strong>{row.title}</strong>
        <span>{row.status.replaceAll('_',' ')}</span>
       </summary>

       <div className="ai-admin-details">
        {Object.entries(row.details).map(([key,value])=>
         <div className="ai-admin-field" key={key}>
          <strong>{key.replaceAll('_',' ')}</strong>

          {typeof value==='object'&&value!==null
           ?<pre>{JSON.stringify(value,null,2)}</pre>
           :<p>{value===null?'Not established':String(value)}</p>}
         </div>
        )}
       </div>
      </details>
     )}

     <div className="ai-admin-pagination">
      <button className="btn btn-outline btn-sm"
       disabled={page===0}
       onClick={()=>setPage(x=>x-1)}>
       Previous
      </button>

      <span>Page {page+1}</span>

      <button className="btn btn-outline btn-sm"
       disabled={(page+1)*limit>=(data?.total||0)}
       onClick={()=>setPage(x=>x+1)}>
       Next
      </button>
     </div>

    </>}

  </section>
 </div>
}
'''
)

create(
    "frontend/src/pages/admin-admission-intelligence.css",
    r'''
.ai-admin {
 display:grid;
 gap:20px;
}
.ai-admin-header {
 padding:24px;
 display:flex;
 justify-content:space-between;
 align-items:flex-start;
 gap:20px;
}
.ai-admin-header h2 {
 margin:8px 0;
 font-size:28px;
}
.ai-admin-header p {
 color:#64748b;
}
.ai-admin-blockers {
 padding:22px;
 border-left:4px solid #d97706;
}
.ai-admin-blockers h3 {
 display:flex;
 align-items:center;
 gap:8px;
}
.ai-admin-blockers p {
 margin:9px 0;
}
.ai-admin-review {
 padding:22px;
 min-width:0;
}
.ai-admin-filters {
 display:grid;
 grid-template-columns:1fr 1fr;
 gap:16px;
 margin:20px 0;
}
.ai-admin-filters label {
 display:grid;
 gap:8px;
 min-width:0;
 font-weight:600;
 font-size:13px;
}
.ai-admin-search {
 display:flex;
 align-items:center;
 gap:8px;
 min-height:44px;
 padding:0 12px;
 border:1px solid #dbe5df;
 border-radius:9px;
}
.ai-admin-search input {
 border:0;
 outline:none;
 width:100%;
 min-width:0;
 background:transparent;
 color:inherit;
}
.ai-admin-record {
 border:1px solid #dbe5df;
 border-radius:10px;
 margin:10px 0;
}
.ai-admin-record summary {
 padding:14px;
 cursor:pointer;
 overflow-wrap:anywhere;
}
.ai-admin-record summary span {
 display:block;
 margin:6px 0 0 14px;
 font-size:11px;
 color:#64748b;
}
.ai-admin-details {
 padding:14px;
 border-top:1px solid #dbe5df;
}
.ai-admin-field {
 margin:12px 0;
 overflow-wrap:anywhere;
}
.ai-admin-field strong {
 font-size:12px;
 text-transform:capitalize;
}
.ai-admin-field pre {
 white-space:pre-wrap;
 overflow-wrap:anywhere;
 overflow:auto;
 max-height:320px;
 font-size:12px;
 padding:12px;
 border-radius:8px;
 background:#f4f7f5;
 color:#183b2c;
}
.ai-admin-pagination {
 display:flex;
 align-items:center;
 justify-content:space-between;
 margin-top:18px;
 gap:12px;
}
@media(max-width:720px){
 .ai-admin-header{flex-direction:column}
 .ai-admin-filters{grid-template-columns:1fr}
}
'''
)

# Add to the SAME administrator dashboard.

name = "frontend/src/pages/Admin.jsx"

source = (root / name).read_text(
    encoding="utf-8-sig"
)

assert "AdminAdmissionIntelligence" not in source

nav_anchor = (
    "['imports','Cutoff datasets',Database]"
)

page_anchor = (
    "{active==='imports'&&"
    "<AdminDataIntegrity user={user}/>}"
)

assert source.count(nav_anchor) == 1
assert source.count(page_anchor) == 1

source = source.replace(

    nav_anchor,

    nav_anchor
    + ",['admission-intelligence',"
      "'Admission Intelligence',ShieldCheck]"
)

source = source.replace(

    page_anchor,

    page_anchor
    + "\n {active==='admission-intelligence'"
      "&&<AdminAdmissionIntelligence/>}"
)

source = (
    "import AdminAdmissionIntelligence from "
    "'./AdminAdmissionIntelligence'\n"
    + source
)

changes[name] = source.encode("utf-8")

# ==========================================
# 9. Backup and install
# ==========================================

records = {}

for name, content in changes.items():

    if name.endswith(".py"):
        compile(
            content.decode("utf-8"),
            name,
            "exec"
        )

    path = root / name

    before = (
        path.read_bytes()
        if path.exists() else None
    )

    if before is not None:

        backup = out / "backups" / name

        backup.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        backup.write_bytes(before)

    records[name] = {
        "before": (
            sha(before)
            if before is not None else None
        ),
        "after": sha(content)
    }

save(manifest, records)

for name, content in changes.items():

    path = root / name

    path.write_bytes(content)

    print("UPDATED:", name)

save(
    out / "bundle-summary.json",
    {
        "records": bundle["records"],
        "bundle_sha256": sha(raw),
        "bundle_bytes": len(raw),
        "queues": {
            key: len(value)
            for key, value in queues.items()
        },
        "production_approved": False
    }
)

print("EVIDENCE_BUNDLE_CREATED: PASS")
print("REVIEW_QUEUES:", len(queues))
print("ADMIN_INTELLIGENCE_SOURCE: PASS")
