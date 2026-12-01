import sys
import json
import shutil
import hashlib
from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])

changes = {}
originals = {}

def read(name):
    if name in changes:
        return changes[name]
    originals.setdefault(name, (ROOT / name).read_bytes())
    return originals[name].decode(
        "utf-8-sig"
    ).replace("\r\n", "\n")

def replace(name, old, new):
    source = read(name)

    if new in source:
        return

    assert source.count(old) == 1, (name, old)
    changes[name] = source.replace(old, new)

def create(name, content):
    path = ROOT / name

    if path.exists():
        assert path.read_text(
            encoding="utf-8-sig"
        ).strip() == content.strip(), name
        return

    changes[name] = content

# ==========================================
# 1. Admin candidate-review React interface
# ==========================================

create(
    "frontend/src/pages/AdminCandidateReview.jsx",
    r'''
import React,{useEffect,useState} from 'react'
import {api} from '../lib/api'
import {Button,Field,Loader,notify,useAuth} from '../components/UI'

const BASE='/admin/admissions/candidate-sources'

const CHECKS={
  official_document:'Official document and checksum verified',
  document_finality:'Document stage and counselling finality verified',
  extraction_completeness:'Extraction completeness checked against original',
  programme_identity:'Programme identity and source labels reviewed',
  engineering_scope:'Engineering programme scope verified',
  category_and_quota:'Category and quota applicability verified',
  existing_import_reconciliation:'Existing imports and corrections reconciled'
}

const emptyReview=()=>({
  verdict:'NEEDS_CORRECTION',
  notes:'',
  official_url:'',
  document_sha256:'',
  publication_date:'',
  reviewed_records:'',
  checks:{}
})

const formatNumber=n=>Number(n||0).toLocaleString('en-IN')

function safeUrl(value){
  try{
    const url=new URL(value)
    return url.protocol==='https:'&&!url.username&&!url.password
      ?url.href:null
  }catch{return null}
}

export default function AdminCandidateReview(){
  const {user,setUser,loading,logout}=useAuth()
  const [email,setEmail]=useState('')
  const [password,setPassword]=useState('')
  const [queue,setQueue]=useState([])
  const [selected,setSelected]=useState('')
  const [detail,setDetail]=useState(null)
  const [review,setReview]=useState(emptyReview)
  const [exam,setExam]=useState('ALL')
  const [year,setYear]=useState('ALL')
  const [status,setStatus]=useState('ALL')
  const [query,setQuery]=useState('')
  const [busy,setBusy]=useState(false)
  const [queueLoading,setQueueLoading]=useState(false)
  const [error,setError]=useState('')
  const [detailError,setDetailError]=useState('')
  const [revision,setRevision]=useState(0)
  const [previewRank,setPreviewRank]=useState('')
  const [previewCategory,setPreviewCategory]=useState('')
  const [previewAck,setPreviewAck]=useState(false)
  const [preview,setPreview]=useState(null)

  const isAdmin=['super_admin','data_admin'].includes(user?.role)
  const isReviewer=user?.role==='super_admin'

  useEffect(()=>{
    setQueue([])
    setSelected('')
    setDetail(null)
    setReview(emptyReview())
    setError('')
  },[user?.id])

  useEffect(()=>{
    if(!isAdmin)return
    let active=true
    setQueueLoading(true)
    setError('')
    api(BASE).then(result=>{
      if(!active)return
      setQueue(result.datasets||[])
    }).catch(e=>{
      if(active)setError(e.message)
    }).finally(()=>{
      if(active)setQueueLoading(false)
    })
    return()=>{active=false}
  },[isAdmin,user?.id,revision])

  useEffect(()=>{
    setDetail(null)
    setDetailError('')
    setReview(emptyReview())
    setPreview(null)
    setPreviewRank('')
    setPreviewCategory('')
    setPreviewAck(false)
    if(!selected||!isAdmin)return
    let active=true
    api(`${BASE}/${encodeURIComponent(selected)}`).then(result=>{
      if(active)setDetail(result)
    }).catch(e=>{
      if(active)setDetailError(e.message)
    })
    return()=>{active=false}
  },[selected,isAdmin,revision])

  const login=async e=>{
    e.preventDefault()
    setBusy(true)
    setError('')
    try{
      const result=await api('/auth/admin/login',{
        method:'POST',body:{email,password}
      })
      setUser(result.user)
      notify.success('Reviewer authenticated')
    }catch(e){
      setError(e.message)
    }finally{
      setPassword('')
      setBusy(false)
    }
  }

  if(loading)return <Loader label="Checking reviewer session"/>

  if(!isAdmin)return <div className="admin-login-bg">
    <div className="admin-login-card">
      <span className="eyebrow">EDUGUIDE AI · SOURCE REVIEW</span>
      <h1>Reviewer workspace</h1>
      <p>Restricted access. Historical candidate data is not approved for paid guidance.</p>
      {user&&<Button onClick={logout}>Sign out of current account</Button>}
      {!user&&<form onSubmit={login}>
        <Field label="Reviewer email">
          <input required type="email" className="input"
            autoComplete="username" value={email}
            onChange={e=>setEmail(e.target.value)}/>
        </Field>
        <Field label="Password">
          <input required type="password" className="input"
            autoComplete="current-password" value={password}
            onChange={e=>setPassword(e.target.value)}/>
        </Field>
        <Button type="submit" loading={busy}
          className="w-full">Sign in</Button>
      </form>}
      {error&&<p role="alert" className="validation-errors">{error}</p>}
    </div>
  </div>

  const filtered=queue.filter(item=>
    (exam==='ALL'||item.exam===exam)&&
    (year==='ALL'||String(item.year)===year)&&
    (status==='ALL'||item.review_status===status)&&
    item.slot.toLowerCase().includes(query.toLowerCase())
  )

  const ready=queue.filter(
    x=>x.review_status==='READY_FOR_RELEASE_REVIEW'
  ).length

  const needsCorrection=queue.filter(
    x=>x.review_status==='NEEDS_CORRECTION'
  ).length

  const pending=queue.filter(
    x=>x.review_status==='PENDING_REVIEW'
  ).length

  const recordCount=queue.reduce(
    (sum,item)=>sum+Number(item.expected_records||0),0
  )

  const selectedItem=queue.find(x=>x.slot===selected)
  const manifest=detail?.manifest
  const readyReview=review.verdict==='READY_FOR_RELEASE_REVIEW'

  const allChecked=Object.keys(CHECKS).every(
    key=>review.checks[key]===true
  )

  const completeEvidence=Boolean(
    manifest?.official_url_candidates?.length&&
    manifest?.pdf_sha256_candidates?.length&&
    manifest?.pdf_paths?.length
  )

  const submit=async e=>{
    e.preventDefault()
    if(!isReviewer||!selectedItem||!manifest||busy)return

    if(review.notes.trim().length<20){
      notify.error('Enter at least 20 characters of meaningful review notes')
      return
    }

    if(readyReview&&(
      !allChecked||!completeEvidence||
      !review.official_url||!review.document_sha256||
      !review.publication_date||
      Number(review.reviewed_records)!==selectedItem.expected_records
    )){
      notify.error('Complete all source-review checks and evidence fields')
      return
    }

    if(!window.confirm(
      'Record this human review? This does not authorize publication.'
    ))return

    setBusy(true)

    try{
      const payload={
        csv_sha256:selectedItem.csv_sha256,
        verdict:review.verdict,
        notes:review.notes.trim()
      }

      if(readyReview)Object.assign(payload,{
        official_url:review.official_url,
        document_sha256:review.document_sha256,
        publication_date:review.publication_date,
        reviewed_records:Number(review.reviewed_records),
        checks:review.checks
      })

      await api(`${BASE}/${encodeURIComponent(selected)}/review`,{
        method:'POST',body:payload
      })

      notify.success('Review recorded. Production remains locked.')
      setRevision(value=>value+1)

    }catch(e){
      notify.error(e.message)
    }finally{
      setBusy(false)
    }
  }

  const runPreview=async e=>{
    e.preventDefault()
    if(!selectedItem||!previewAck||busy)return
    setBusy(true)
    setPreview(null)

    try{
      const result=await api('/admin/admissions/candidate-preview',{
        method:'POST',
        body:{
          exam:selectedItem.exam,
          rank:previewRank.trim(),
          category:previewCategory.trim().toUpperCase(),
          evidence_year:selectedItem.year,
          round_no:selectedItem.round_no,
          quota:selectedItem.quota,
          acknowledge_candidate:true,
          interests:[]
        }
      })
      setPreview(result)
    }catch(e){
      notify.error(e.message)
    }finally{
      setBusy(false)
    }
  }

  return <div style={{padding:20,maxWidth:1450,margin:'auto'}}>
    <div className="admin-section-intro row-intro">
      <div>
        <span className="eyebrow">HISTORICAL DATA GOVERNANCE</span>
        <h2>Source review workspace</h2>
        <p>{user.email} · {user.role}</p>
      </div>
      <div style={{display:'flex',gap:8,flexWrap:'wrap'}}>
        <Button variant="outline" disabled={busy}
          onClick={()=>setRevision(x=>x+1)}>Refresh</Button>
        <Button variant="ghost" disabled={busy}
          onClick={logout}>Sign out</Button>
      </div>
    </div>

    <div className="insight-banner" role="status">
      <strong>Production release locked.</strong>
      Candidate data and human reviews cannot authorize payments or publication.
    </div>

    <div className="stats-grid" style={{margin:'20px 0'}}>
      {[
        ['Candidate records',formatNumber(recordCount)],
        ['Pending review',pending],
        ['Needs correction',needsCorrection],
        ['Ready for release review',ready]
      ].map(([label,value])=>
        <div key={label} className="stat-card">
          <span>{label}</span><strong>{value}</strong>
        </div>
      )}
    </div>

    <section className="admin-panel" style={{padding:18}}>
      <h3>Historical source inventory</h3>
      <p className="muted">{queue.length} datasets · 0 production-approved records</p>
      <div style={{display:'flex',gap:10,flexWrap:'wrap',margin:'15px 0'}}>
        <input className="input" style={{maxWidth:250}}
          placeholder="Search source identifier" aria-label="Search sources"
          value={query} onChange={e=>setQuery(e.target.value)}/>
        <select className="input select" style={{maxWidth:170}}
          aria-label="Exam" value={exam} onChange={e=>setExam(e.target.value)}>
          <option value="ALL">All examinations</option>
          <option>KCET</option><option>COMEDK</option>
        </select>
        <select className="input select" style={{maxWidth:160}}
          aria-label="Year" value={year} onChange={e=>setYear(e.target.value)}>
          <option value="ALL">All years</option>
          {[2026,2025,2024,2023,2022].map(y=><option key={y}>{y}</option>)}
        </select>
        <select className="input select" style={{maxWidth:240}}
          aria-label="Review status" value={status}
          onChange={e=>setStatus(e.target.value)}>
          <option value="ALL">All review states</option>
          <option value="PENDING_REVIEW">Pending review</option>
          <option value="NEEDS_CORRECTION">Needs correction</option>
          <option value="READY_FOR_RELEASE_REVIEW">Ready for release review</option>
        </select>
      </div>
      {queueLoading&&<Loader label="Loading source inventory"/>}
      {error&&<div className="validation-errors" role="alert">{error}</div>}
      <div className="table-wrap">
        <table className="data-table">
          <thead><tr>
            <th>Dataset</th><th>Records</th><th>Blockers</th>
            <th>Review state</th><th>Action</th>
          </tr></thead>
          <tbody>{filtered.map(item=>
            <tr key={item.slot}>
              <td><b>{item.slot}</b><br/><small>{item.document_stage}</small></td>
              <td>{formatNumber(item.expected_records)}</td>
              <td>{item.blockers?.length||0}</td>
              <td>{item.review_status.replaceAll('_',' ')}</td>
              <td><button className="btn btn-outline btn-sm"
                disabled={busy} onClick={()=>setSelected(item.slot)}>
                {selected===item.slot?'Selected':'Inspect'}
              </button></td>
            </tr>
          )}</tbody>
        </table>
      </div>
      {!filtered.length&&!queueLoading&&!error&&<p>No matching sources.</p>}
    </section>

    {selected&&<section className="admin-panel" style={{padding:22,marginTop:20}}>
      <div className="row-intro">
        <h3>{selected}</h3>
        <Button variant="ghost" disabled={busy}
          onClick={()=>setSelected('')}>Close inspection</Button>
      </div>

      {detailError&&<div role="alert" className="validation-errors">{detailError}</div>}
      {!detail&&!detailError&&<Loader label="Loading source evidence"/>}

      {manifest&&<>
        <p><strong>Document stage:</strong> {manifest.document_stage}</p>
        <p><strong>Original CSV:</strong> {manifest.csv_path}</p>
        <p style={{overflowWrap:'anywhere'}}>
          <strong>CSV SHA-256:</strong> <code>{manifest.csv_sha256}</code>
        </p>

        <h4>Original source documents</h4>

        {(manifest.official_url_candidates||[]).map((url,i)=>
          <p key={i} style={{overflowWrap:'anywhere'}}>
            {safeUrl(url)?<a href={safeUrl(url)} target="_blank"
              rel="noopener noreferrer">{url}</a>:url}
          </p>
        )}

        {(manifest.pdf_paths||[]).map((path,i)=>
          <p key={i} style={{overflowWrap:'anywhere'}}>
            <code>{path}</code>
          </p>
        )}

        {(manifest.pdf_sha256_candidates||[]).map((hash,i)=>
          <p key={i} style={{overflowWrap:'anywhere'}}><code>{hash}</code></p>
        )}

        <p className="muted">
          Candidate links and hashes require independent verification.
          Open local PDF paths from your project directory.
        </p>

        <h4>Outstanding preparation blockers</h4>
        <div className="validation-errors">
          {(manifest.blockers||[]).map((item,i)=><p key={i}>{item}</p>)}
        </div>

        <details style={{margin:'15px 0'}}>
          <summary>Category inventory and full source manifest</summary>
          <pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere',
            maxHeight:420,overflow:'auto'}}>
            {JSON.stringify(manifest,null,2)}
          </pre>
        </details>

        <details style={{margin:'20px 0'}}>
          <summary>Test historical recommendations</summary>
          <form onSubmit={runPreview} style={{display:'grid',gap:12,marginTop:12}}>
            <Field label="Student rank">
              <input className="input" inputMode="decimal" required
                value={previewRank}
                onChange={e=>setPreviewRank(e.target.value)}/>
            </Field>
            <Field label="Exact historical category">
              <input className="input" required value={previewCategory}
                onChange={e=>setPreviewCategory(e.target.value)}/>
            </Field>
            <label>
              <input type="checkbox" required checked={previewAck}
                onChange={e=>setPreviewAck(e.target.checked)}/>
              {' '}I acknowledge that these are unapproved candidate records.
            </label>
            <Button type="submit" loading={busy}>Run candidate preview</Button>
          </form>
          {preview&&<>
            <p>{preview.coverage_status} · {preview.matching_programmes} matches</p>
            <p className="muted">{preview.notice}</p>
            <div className="table-wrap"><table className="data-table">
              <thead><tr><th>College</th><th>Branch</th><th>Rank</th><th>Historical fit</th></tr></thead>
              <tbody>{preview.recommendations.map(item=>
                <tr key={item.internal_programme_id}>
                  <td>{item.college}</td><td>{item.branch}</td>
                  <td>{item.closing_rank}</td>
                  <td>{item.fit.replaceAll('_',' ')}</td>
                </tr>
              )}</tbody>
            </table></div>
          </>}
        </details>

        <h4>Review history</h4>

        {!detail.review_history.length&&<p>No human review recorded.</p>}

        {detail.review_history.map(item=>
          <details key={item.id} style={{marginBottom:10}}>
            <summary>
              {item.details.verdict} · {item.created_at}
            </summary>
            <p>Reviewer ID: {item.actor_id}</p>
            <p>{item.details.notes}</p>
            <pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>
              {JSON.stringify(item.details,null,2)}
            </pre>
          </details>
        )}

        {isReviewer?<form onSubmit={submit}
          style={{display:'grid',gap:14,marginTop:24}}>
          <h3>Record human source review</h3>

          <Field label="Review decision">
            <select className="input select" value={review.verdict}
              onChange={e=>setReview({
                ...emptyReview(),notes:review.notes,verdict:e.target.value
              })}>
              <option value="NEEDS_CORRECTION">Needs correction</option>
              <option value="READY_FOR_RELEASE_REVIEW">
                Ready for release review
              </option>
            </select>
          </Field>

          {readyReview&&<>
            {!completeEvidence&&<p role="alert">
              Required source evidence is missing. Record a correction instead.
            </p>}
            <Field label="Independently verified official URL">
              <select required className="input select" value={review.official_url}
                onChange={e=>setReview({...review,official_url:e.target.value})}>
                <option value="">Select verified document URL</option>
                {(manifest.official_url_candidates||[]).map((x,i)=>
                  <option key={i} value={x}>{x}</option>
                )}
              </select>
            </Field>
            <Field label="Verified original PDF checksum">
              <select required className="input select" value={review.document_sha256}
                onChange={e=>setReview({...review,document_sha256:e.target.value})}>
                <option value="">Select verified SHA-256</option>
                {(manifest.pdf_sha256_candidates||[]).map((x,i)=>
                  <option key={i} value={x}>{x}</option>
                )}
              </select>
            </Field>
            <Field label="Original publication date">
              <input required type="date" className="input"
                value={review.publication_date}
                onChange={e=>setReview({...review,publication_date:e.target.value})}/>
            </Field>
            <Field label="Independently reviewed record count">
              <input required type="number" min="1" step="1" className="input"
                value={review.reviewed_records}
                onChange={e=>setReview({...review,reviewed_records:e.target.value})}/>
            </Field>
            {Object.entries(CHECKS).map(([key,label])=>
              <label key={key} style={{display:'flex',gap:8,alignItems:'start'}}>
                <input type="checkbox" required checked={Boolean(review.checks[key])}
                  onChange={e=>setReview({
                    ...review,checks:{...review.checks,[key]:e.target.checked}
                  })}/>
                {label}
              </label>
            )}
          </>}

          <Field label="Review notes and supporting observations">
            <textarea className="input" rows={5} required
              minLength={20} maxLength={4000} value={review.notes}
              onChange={e=>setReview({...review,notes:e.target.value})}/>
          </Field>

          <Button type="submit" loading={busy}
            disabled={readyReview&&(!allChecked||!completeEvidence)}>
            Record review — no publication
          </Button>
        </form>:<p>Read-only access. Only super administrators can submit source reviews.</p>}
      </>}
    </section>}

    <section className="admin-panel" style={{padding:20,marginTop:20}}>
      <h3>Release readiness</h3>
      <p>Human reviews ready for further examination: {ready} / {queue.length}</p>
      <p>Production-approved records: 0</p>
      <p>Student payments: blocked</p>
      <p>Unresolved historical evidence must be corrected and independently
        authorized before a release. No publish action is available here.</p>
    </section>
  </div>
}
'''
)

# Existing application route and admin workspace navigation.

main = "frontend/src/main.jsx"

replace(
    main,
    "import Admin,{AdminLogin} from './pages/Admin'",
    """import Admin,{AdminLogin} from './pages/Admin'
import AdminCandidateReview from './pages/AdminCandidateReview'"""
)

replace(
    main,
    '<Route path="/admin" element={<Admin/>}/>',
    '<Route path="/admin" element={<Admin/>}/><Route path="/admin/source-review" element={<AdminCandidateReview/>}/>'
)

admin = "frontend/src/pages/Admin.jsx"

replace(
    admin,
    "import AdminDataIntegrity from './AdminDataIntegrity'",
    """import AdminDataIntegrity from './AdminDataIntegrity'
import AdminCandidateReview from './AdminCandidateReview'"""
)

replace(
    admin,
    "['imports','Cutoff datasets',Database]",
    "['imports','Cutoff datasets',Database],['candidate-review','Candidate review',ShieldCheck]"
)

replace(
    admin,
    "{active==='imports'&&<AdminDataIntegrity user={user}/>}",
    """{active==='imports'&&<AdminDataIntegrity user={user}/>}
 {active==='candidate-review'&&<AdminCandidateReview/>}"""
)

# ==========================================
# 2. Isolated review-only ASGI application.
# No normal bootstrap, payment or publishing.
# ==========================================

create(
    "backend/app/review_workspace.py",
    r'''
"""Local review-only application. Not a production deployment."""

import os
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.features.auth.routes import router as auth_router
from app.features.predictions.candidate_preview import router as review_router

settings = get_settings()

url = make_url(settings.database_url)

if not (
    settings.demo
    and url.host == "eduguide-candidate-db"
    and url.database == "candidate_admission_test"
    and url.username == "candidate_test"
    and os.getenv("EDUGUIDE_ENABLE_CANDIDATE_PREVIEW") == "1"
    and len(settings.secret_key) >= 32
    and not settings.secret_key.startswith("CHANGE_ME")
):
    raise RuntimeError("Isolated review workspace configuration required")

ROOT = Path("/review-web")

ORIGIN = "http://127.0.0.1:8012"

app = FastAPI(
    title="EduGuide Local Source Review",
    docs_url=None,
    redoc_url=None,
    openapi_url=None
)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1"]
)

AUTH = {
    ("POST", "/api/v1/auth/admin/login"),
    ("GET", "/api/v1/auth/me"),
    ("POST", "/api/v1/auth/logout")
}

QUEUE = "/api/v1/admin/admissions/candidate-sources"
PREVIEW = "/api/v1/admin/admissions/candidate-preview"

DETAIL = re.compile(
    re.escape(QUEUE) + r"/[A-Za-z0-9_-]{1,80}"
)

REVIEW = re.compile(
    re.escape(QUEUE) + r"/[A-Za-z0-9_-]{1,80}/review"
)

@app.middleware("http")
async def isolate(request: Request, call_next):

    path = request.url.path
    method = request.method

    if path.startswith("/api"):

        allowed = (
            (method, path) in AUTH
            or (method == "GET" and path == QUEUE)
            or (method == "GET" and DETAIL.fullmatch(path))
            or (method == "POST" and REVIEW.fullmatch(path))
            or (method == "POST" and path == PREVIEW)
        )

        if not allowed:
            return JSONResponse(
                {"detail":"Unavailable in review workspace"},
                status_code=404
            )

        if method == "POST":

            origin = request.headers.get("origin")

            if origin and origin != ORIGIN:
                return JSONResponse(
                    {"detail":"Untrusted origin"},
                    status_code=403
                )

            if not request.headers.get(
                "content-type",""
            ).startswith("application/json"):

                return JSONResponse(
                    {"detail":"JSON content required"},
                    status_code=415
                )

    response = await call_next(request)

    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"

    return response


app.include_router(auth_router, prefix="/api/v1")
app.include_router(review_router, prefix="/api/v1")


@app.get("/health")
def health():
    return {
        "status":"ok",
        "workspace":"candidate-review",
        "production_release_enabled":False
    }


@app.get("/")
def index():
    return RedirectResponse("/admin/source-review")


@app.get("/admin/source-review")
def frontend():
    return FileResponse(ROOT / "index.html")


app.mount(
    "/assets",
    StaticFiles(directory=ROOT / "assets"),
    name="review-assets"
)
'''
)

# ==========================================
# 3. Safe source installation.
# ==========================================

for name, content in changes.items():

    if name.endswith(".py"):
        compile(content, name, "exec")

    if name in originals:
        path = ROOT / name
        assert path.read_bytes() == originals[name]

        backup = OUT / "backups" / name
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)

written = []

try:
    for name, content in changes.items():

        path = ROOT / name

        if name in originals:
            assert path.read_bytes() == originals[name]
        else:
            assert not path.exists()

        written.append(name)
        path.write_text(content, encoding="utf-8")

except Exception:
    for name in written:
        path = ROOT / name

        if name in originals:
            path.write_bytes(originals[name])
        else:
            path.unlink(missing_ok=True)

    raise

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

manifest = {
    name:{
        "before":sha(originals[name]) if name in originals else None,
        "after":sha((ROOT / name).read_bytes())
    }
    for name in changes
}

(OUT / "source-change-manifest.json").write_text(
    json.dumps(manifest,indent=2),
    encoding="utf-8"
)

for name in changes:
    print("PATCHED:",name)

print("ADMIN_REVIEW_SOURCE_INTEGRATION: PASS")
print("REVIEW_ONLY_APPLICATION: CREATED")
print("DATABASE_MIGRATION_ADDED: NO")
