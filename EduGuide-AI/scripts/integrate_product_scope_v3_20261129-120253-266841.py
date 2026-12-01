import sys
import re
import json
import hashlib

from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])
mode = sys.argv[3]

manifest_path = out / "source-change-manifest.json"
backup_root = out / "backups"


def sha(value):
    return hashlib.sha256(value).hexdigest()


if mode == "rollback":

    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )

    for name, info in manifest.items():

        path = root / name
        current = sha(path.read_bytes()) if path.exists() else None

        if current == info["before"]:
            continue

        if current != info["after"]:
            raise RuntimeError(
                "Unexpected external source change: " + name
            )

        if info["before"] is None:
            path.unlink()
        else:
            path.write_bytes((backup_root / name).read_bytes())

    print("PRODUCT_SCOPE_ROLLBACK: PASS")
    sys.exit(0)


inspection = json.loads(
    Path(sys.argv[4]).read_text(encoding="utf-8-sig")
)

phase7 = json.loads(
    Path(sys.argv[5]).read_text(encoding="utf-8-sig")
)

old_test = Path(sys.argv[6])
new_test = Path(sys.argv[7])

expected = {
    item["file"]: item["sha256"]
    for item in inspection
}

expected.update({
    name: metadata["after"]
    for name, metadata in phase7.items()
})

changes = {}


def read(name):

    path = root / name
    raw = path.read_bytes()

    if name in expected:
        assert sha(raw) == expected[name], (
            "Source checksum mismatch", name
        )

    return raw.decode("utf-8-sig").replace("\r\n", "\n")


def replace(text, old, new):

    assert text.count(old) == 1, (
        "Unexpected source anchor",
        old[:150]
    )

    return text.replace(old, new)


def regex(text, pattern, replacement):

    result, count = re.subn(
        pattern,
        lambda match: replacement,
        text,
        flags=re.S
    )

    assert count == 1, (
        "Unexpected regex anchor", pattern[:150], count
    )

    return result


def create(name, source):

    assert not (root / name).exists(), (
        "New file already exists", name
    )

    changes[name] = source


# ==========================================
# 2. Remove budget from student API
# ==========================================

name = "backend/app/features/predictions/routes.py"
source = read(name)

source = replace(
    source,
    "    budget: str = Field(default='Any', max_length=40)\n",
    ""
)

source = replace(
    source,
    "Prediction(user_id=user.id, **body.model_dump())",
    "Prediction(user_id=user.id, budget='Any', **body.model_dump())"
)

source = replace(
    source,
    "'location': p.location, 'budget': p.budget,",
    "'location': p.location,"
)

changes[name] = source


# ==========================================
# 3. Remove student fee-dependent intelligence
# ==========================================

name = "backend/app/features/predictions/student_intelligence.py"
source = read(name)

source = replace(
    source,
    'VERSION = "unified-student-demo-v1"',
    'VERSION = "unified-student-demo-v2"'
)

source = regex(
    source,
    r"def selected_budget\(value\):.*?(?=def calculate\()",
    ""
)

source = replace(
    source,
    """    annual_budget = selected_budget(
        prediction.budget
    )

""",
    ""
)

source = replace(
    source,
    "current_enricher(annual_budget)",
    "current_enricher()"
)

source = replace(
    source,
    """else make_enricher(
            annual_budget=annual_budget
        )""",
    "else make_enricher()"
)

# Preserve seat evidence, directory evidence and career evidence.
# Remove fee information from new student recommendation records.

source = replace(
    source,
    """        metadata = {
            **metadata,""",
    """        for row in enriched:
            for key in (
                "fee_evidence",
                "fee_status",
                "budget_status"
            ):
                row.pop(key, None)

        metadata = {
            key: value
            for key, value in metadata.items()
            if "fee" not in key and "budget" not in key
        }

        metadata = {
            **metadata,"""
)

source = regex(
    source,
    r',\n        "budget_filter_applied":\s*'
    r'forecast\["budget_filter_applied"\],'
    r'\n        "excluded_unknown_fee":\s*'
    r'forecast\["excluded_unknown_fee"\],'
    r'\n        "excluded_above_budget":\s*'
    r'forecast\["excluded_above_budget"\]',
    ""
)

source = regex(
    source,
    r'        "budget_filter_applied":\s*'
    r'forecast\["budget_filter_applied"\],'
    r'\n        "annual_budget_inr":\s*'
    r'forecast\["annual_budget_inr"\],\n',
    ""
)

source = replace(
    source,
    """            "Budget comparisons use available historical "
            "listed fees. Placement and current vacancy "
""",
    """            "Placement and current vacancy "
"""
)

changes[name] = source


# ==========================================
# 4. Preserve simulated payment protections
# ==========================================

name = "backend/app/features/payments/service.py"
source = read(name)

source = replace(
    source,
    'result.get("version") == "unified-student-demo-v1"',
    'result.get("version") == "unified-student-demo-v2"'
)

changes[name] = source


# ==========================================
# 5. Version new fee-free PDF reports
# ==========================================

# Keep the original renderer unchanged.
# Previously purchased V1 reports still use their original format.

source = read(
    "backend/app/features/reports/unified_pdf.py"
)

source = replace(
    source,
    '"unified-student-demo-v1"',
    '"unified-student-demo-v2"'
)

source = replace(
    source,
    """            "Location: "+prediction.location+
            " | Budget: "+prediction.budget""",
    """            "Location: "+prediction.location"""
)

source = replace(
    source,
    '        fee = item.get("fee_evidence")\n',
    ""
)

source = regex(
    source,
    r'            paragraph\(\n'
    r'                "Listed annual fee: ".*?'
    r'            \),\n',
    ""
)

source = regex(
    source,
    r'        if fee:\n.*?'
    r'(?=        for evidence in item.get)',
    ""
)

# Use retained historical seat evidence where available.

source = replace(
    source,
    "        story.append(\n            KeepTogether(lines)\n        )",
    """        seats = item.get("seat_evidence")

        if seats:
            lines.append(
                paragraph(
                    "Historical seat intake: "+
                    str(seats["total_seats"])+
                    " (published "+str(seats["year"])+
                    "; not current vacancies)"
                )
            )

        story.append(
            KeepTogether(lines)
        )"""
)

create(
    "backend/app/features/reports/unified_pdf_v2.py",
    source
)

name = "backend/app/features/reports/routes.py"
source = read(name)

source = replace(
    source,
    '''    if (p.result or {}).get("version") == "unified-student-demo-v1":

        from .unified_pdf import render_unified_pdf''',
    '''    version = (p.result or {}).get("version")

    if version in {
        "unified-student-demo-v1",
        "unified-student-demo-v2"
    }:

        if version == "unified-student-demo-v2":
            from .unified_pdf_v2 import render_unified_pdf
        else:
            from .unified_pdf import render_unified_pdf'''
)

changes[name] = source


# ==========================================
# 6. Free public career research API
# ==========================================

name = "backend/app/features/career/routes.py"
source = read(name)

source += '''

@router.get("/career/research-feed")
def public_research_feed(
    response: Response,
    domain: str | None = None,
    limit: int = 30
):
    """Public, payment-independent experimental evidence feed."""

    from app.core.config import get_settings
    from .pipeline import redis_client, latest_snapshot
    from .notifications import prepare_updates
    from redis.exceptions import RedisError

    response.headers["Cache-Control"] = "no-store"

    if domain is not None and domain not in DOMAINS:
        raise HTTPException(422, "Unknown technology domain")

    if not 1 <= limit <= 100:
        raise HTTPException(422, "Limit must be between 1 and 100")

    base = {
        "free_access": True,
        "payment_required": False,
        "domains": list(DOMAINS),
        "items": [],
        "experimental": True,
        "production_approved": False
    }

    # Existing raw research snapshots are experimental.
    # Do not promote them to production automatically.

    if not get_settings().demo:
        return {
            **base,
            "status": "RESEARCH_RELEASE_REVIEW_REQUIRED"
        }

    client = None

    try:
        client = redis_client()
        cached = latest_snapshot(client)

        if not cached:
            return {**base, "status": "NO_SNAPSHOT"}

        snapshot = cached["snapshot"]

        rows = prepare_updates(
            snapshot,
            datetime.now(timezone.utc)
        )

        if domain:
            rows = [
                row for row in rows
                if domain in row["domains"]
            ]

        fields = (
            "evidence_id", "title", "provider",
            "source_url", "source_date", "kind",
            "domains"
        )

        return {
            **base,
            "status": "AVAILABLE" if rows else "NO_MATCHES",
            "observed_at": snapshot["observed_at"],
            "items": [
                {
                    **{key: row[key] for key in fields},
                    "verification": "SOURCE_METADATA_ONLY"
                }
                for row in rows[:limit]
            ]
        }

    except (RedisError, ValueError, KeyError, TypeError):
        return {
            **base,
            "status": "STALE_OR_UNAVAILABLE"
        }

    finally:
        if client is not None:
            client.close()
'''

changes[name] = source


# ==========================================
# 7. Remove budget from frontend form
# ==========================================

name = "frontend/src/pages/Predict.jsx"
source = read(name)

source = replace(
    source,
    ",budget:'Any'",
    ""
)

# Prevent previously saved browser drafts from
# silently resubmitting a removed budget field.

source = replace(
    source,
    """try{return {...initial,...JSON.parse(sessionStorage.getItem('eduguide_draft')||'{}')}}""",
    """try{
        const saved=JSON.parse(sessionStorage.getItem('eduguide_draft')||'{}')
        delete saved.budget
        return {...initial,...saved}
    }"""
)

source = regex(
    source,
    r'<Field label="Approximate annual fee budget">.*?</Field>',
    ""
)

source = replace(
    source,
    ",['Budget',form.budget]",
    ""
)

source = replace(
    source,
    "Campus addresses and college fees require independent verification.",
    "Campus addresses require independent verification."
)

changes[name] = source


# ==========================================
# 8. Remove fees from report interface
# ==========================================

name = "frontend/src/pages/Reports.jsx"
source = read(name)

source = regex(
    source,
    r'<p><strong>Annual fee reference:.*?'
    r'Published fee source\s*</a>}',
    """{x.seat_evidence&&<p>
        <strong>Historical seat intake:</strong>{' '}
        {x.seat_evidence.total_seats} seats
        ({x.seat_evidence.year}; not current vacancies)
      </p>}"""
)

source = replace(
    source,
    "import CareerUpdates from '../components/CareerUpdates'\n",
    ""
)

source = replace(
    source,
    "{user?.role==='student'&&<CareerUpdates key={user.id}/>}",
    ""
)

source = replace(
    source,
    "Course content, skill flexibility, affordability and your interests",
    "Course content, skill flexibility and your interests"
)

changes[name] = source


name = "frontend/src/pages/ShortlistCompare.jsx"
source = read(name)

source = replace(
    source,
    "Fees, placements and live seat availability are not verified.",
    "Placement figures and live seat availability are not verified."
)

changes[name] = source


name = "backend/app/features/predictions/shortlist.py"
source = read(name)

source = replace(
    source,
    "['Annual fees', 'Placements', 'Seat availability']",
    "['Placements', 'Seat availability']"
)

changes[name] = source


# ==========================================
# 9. Two-section public dashboard
# ==========================================

name = "frontend/src/pages/Home.jsx"
source = read(name)

source = replace(
    source,
    "export default function Home()",
    "export function CollegeLanding()"
)

source += '''

export default function Home(){
 return <><Header/><main className="shell">
  <section style={{padding:'64px 0 30px'}}>
   <SectionLabel>ENGINEERING ADMISSION AND CAREER INTELLIGENCE</SectionLabel>
   <h1 style={{fontSize:'clamp(32px,5vw,52px)'}}>
     Build your engineering future.
   </h1>
   <p className="muted">
     Explore your career options and make informed admission decisions.
   </p>
  </section>

  <div className="form-grid" style={{marginBottom:60}}>
   <article className="benefit-card" style={{padding:30}}>
    <div className="benefit-icon"><GraduationCap size={30}/></div>
    <SectionLabel>PERSONALIZED PAID REPORTS</SectionLabel>
    <h2>College Intelligence</h2>
    <p>Discover engineering colleges and branches using your
       KCET or COMEDK rank and preferences.</p>
    <div style={{margin:'24px 0',lineHeight:2}}>
     <div><Check size={15}/> Admission cutoff intelligence</div>
     <div><Check size={15}/> Personalized college recommendations</div>
     <div><Check size={15}/> College shortlist and comparison</div>
     <div><Check size={15}/> Downloadable admission reports</div>
    </div>
    <Link className="btn btn-primary" to="/college-intelligence">
      Explore College Intelligence <ArrowRight size={17}/>
    </Link>
   </article>

   <article className="benefit-card" style={{padding:30}}>
    <div className="benefit-icon"><BrainCircuit size={30}/></div>
    <SectionLabel>FREE FOR EVERYONE</SectionLabel>
    <h2>Career Intelligence</h2>
    <p>Discover engineering pathways and explore source-linked
       research, technology and employment developments.</p>
    <div style={{margin:'24px 0',lineHeight:2}}>
     <div><Check size={15}/> Engineering branch discovery</div>
     <div><Check size={15}/> Eight technology domains</div>
     <div><Check size={15}/> Academic and industry research</div>
     <div><Check size={15}/> Personalized technology updates</div>
    </div>
    <Link className="btn btn-primary" to="/career-intelligence">
      Explore Career Intelligence <ArrowRight size={17}/>
    </Link>
   </article>
  </div>
 </main><Footer/></>
}
'''

changes[name] = source


# ==========================================
# 10. Free Career Intelligence dashboard
# ==========================================

create(
    "frontend/src/pages/CareerIntelligence.jsx",
    r'''
import React,{useEffect,useState} from 'react'
import {Link} from 'react-router-dom'
import {BrainCircuit,BookOpen,ArrowRight,Check} from 'lucide-react'
import {Header,Footer,SectionLabel,Button,useAuth} from '../components/UI'
import CareerUpdates from '../components/CareerUpdates'
import {api} from '../lib/api'

function FreeSignIn(){
 const {setUser}=useAuth()
 const [email,setEmail]=useState('')
 const [code,setCode]=useState('')
 const [requested,setRequested]=useState(false)
 const [demoCode,setDemoCode]=useState('')
 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')

 async function submit(event){
  event.preventDefault()
  setBusy(true)
  setError('')
  try{
   if(!requested){
    const result=await api('/auth/otp/request',{
     method:'POST',body:{email}
    })
    setDemoCode(result.demo_code||'')
    setRequested(true)
   }else{
    const result=await api('/auth/otp/verify',{
     method:'POST',body:{email,code}
    })
    setUser(result.user)
   }
  }catch(e){setError(e.message)}
  finally{setBusy(false)}
 }

 return <form onSubmit={submit}>
  <h3>Personalize your free career updates</h3>
  <p className="muted">Sign in only to save your interests and receive notifications.
    No college report purchase is required.</p>
  <label>Email address</label>
  <input className="input" type="email" required
    disabled={requested||busy} value={email}
    onChange={e=>setEmail(e.target.value)}/>
  {requested&&<>
   <label>Verification code</label>
   <input className="input" inputMode="numeric"
     required pattern="[0-9]{6}" maxLength={6}
     value={code} onChange={e=>setCode(e.target.value)}/>
   {demoCode&&<p>Local demo code: {demoCode}</p>}
   <button type="button" className="text-button"
     onClick={()=>{setRequested(false);setCode('')}}>Change email</button>
  </>}
  <p className="micro">Read our <Link to="/legal/privacy">Privacy Notice</Link>.</p>
  {error&&<p role="alert">{error}</p>}
  <Button type="submit" loading={busy}>
    {requested?'Verify email':'Continue with email'}
  </Button>
 </form>
}

export default function CareerIntelligence(){

 const {user,loading}=useAuth()
 const [interests,setInterests]=useState([])
 const [selected,setSelected]=useState([])
 const [pathways,setPathways]=useState(null)
 const [domain,setDomain]=useState('')
 const [kind,setKind]=useState('')
 const [feed,setFeed]=useState(null)
 const [trends,setTrends]=useState([])
 const [error,setError]=useState('')
 const [busy,setBusy]=useState(false)

 useEffect(()=>{
  api('/career/interests').then(setInterests)
   .catch(e=>setError(e.message))
  api('/career/trends').then(setTrends)
   .catch(()=>{})
 },[])

 useEffect(()=>{
  let active=true
  setFeed(null)
  api('/career/research-feed?limit=100'+
   (domain?'&domain='+encodeURIComponent(domain):''))
   .then(value=>{if(active)setFeed(value)})
   .catch(()=>{if(active)setFeed({
    status:'UNAVAILABLE',items:[],domains:[]
   })})
  return ()=>{active=false}
 },[domain])

 async function discover(){
  setBusy(true)
  setError('')
  try{
   setPathways(await api('/career/discover',{
    method:'POST',body:{interests:selected}
   }))
  }catch(e){setError(e.message)}
  finally{setBusy(false)}
 }

 const items=(feed?.items||[]).filter(
  item=>!kind||item.kind===kind
 )

 return <><Header/><main className="shell" style={{padding:'40px 0'}}>
  <SectionLabel>FREE CAREER INTELLIGENCE</SectionLabel>
  <h1>Explore your engineering future.</h1>
  <p className="muted">Discover branches, research, industry developments
    and technology pathways. No payment required.</p>

  <section className="method-card" style={{margin:'28px 0'}}>
   <h2><BrainCircuit size={22}/> Engineering branch discovery</h2>
   <p>Choose up to five interests, or explore all available pathways.</p>

   <div className="chip-grid">
    {interests.map(item=><button type="button" key={item.name}
      className={'choice-chip '+(selected.includes(item.name)?'selected':'')}
      aria-pressed={selected.includes(item.name)}
      disabled={!selected.includes(item.name)&&selected.length>=5}
      onClick={()=>setSelected(old=>old.includes(item.name)
       ?old.filter(x=>x!==item.name):[...old,item.name])}>
      {selected.includes(item.name)&&<Check size={15}/>} {item.name}
    </button>)}
   </div>

   <Button loading={busy} onClick={discover}>
     Discover engineering pathways <ArrowRight size={16}/>
   </Button>

   {error&&<p role="alert">{error}</p>}

   {pathways&&<div style={{marginTop:20}}>
    {pathways.pathways.map(item=>
     <article className="trend-card" key={item.id}>
      <BookOpen size={21}/>
      <div><h3>{item.label}</h3>
       <p>{item.example_programmes.join(' / ')}</p>
       <small>{item.matched_interests.join(', ')}</small>
      </div>
     </article>)}
    <p className="micro">{pathways.notice}</p>
   </div>}
  </section>

  <section className="method-card" style={{margin:'28px 0'}}>
   <h2>Technology research intelligence</h2>
   <p>Source-linked research, industry news and dated hiring evidence.</p>

   <div className="form-grid">
    <select className="input select" aria-label="Technology domain"
      value={domain} onChange={e=>setDomain(e.target.value)}>
      <option value="">All technology domains</option>
      {(feed?.domains||[]).map(value=>
       <option key={value}>{value}</option>)}
    </select>

    <select className="input select" aria-label="Evidence type"
      value={kind} onChange={e=>setKind(e.target.value)}>
      <option value="">All evidence types</option>
      <option value="research">Academic research</option>
      <option value="news">Industry news</option>
      <option value="job">Hiring signals</option>
    </select>
   </div>

   {!feed?<p>Loading research evidence...</p>:
    items.length===0?<p role="status">
      No eligible fresh evidence is available for this selection.
      Status: {feed.status}
    </p>:items.map(item=>
     <article className="trend-card" key={item.evidence_id}>
      <div>
       <small>{item.kind} / {item.domains.join(', ')}</small>
       <h3>{item.title}</h3>
       <p>{item.provider} / {item.source_date}</p>
       <a href={item.source_url} target="_blank"
        rel="noopener noreferrer">Read original source</a>
      </div>
     </article>)}

   <p className="micro">
    Experimental source metadata, not a validated employment forecast.
    Job update dates do not necessarily indicate original posting dates.
   </p>
  </section>

  {trends.length>0&&<section className="method-card">
   <h2>Technology pathways</h2>
   {trends.map(item=>
    <article className="trend-card" key={item.id}>
     <div><h3>{item.technology}</h3>
      <p>{item.summary}</p>
      <small>{item.is_demo?'Illustrative demonstration topic':item.evidence_date}</small>
     </div>
    </article>)}
  </section>}

  <section className="method-card" style={{margin:'28px 0'}}>
   <h2>Personalized career notifications</h2>
   {loading?<p>Checking account...</p>:
    user?.role==='student'?<CareerUpdates key={user.id}/>:
    !user?<FreeSignIn/>:<p>Student account required for personal updates.</p>}
  </section>

  <section className="method-card">
   <h2>Need help with admissions?</h2>
   <p>College Intelligence is a separate paid service.
      All career discovery features above remain free.</p>
   <Link className="btn btn-outline" to="/college-intelligence">
     Explore College Intelligence
   </Link>
  </section>

 </main><Footer/></>
}
'''
)


# ==========================================
# 11. Navigation and routes
# ==========================================

name = "frontend/src/main.jsx"
source = read(name)

source = replace(
    source,
    "import Home from './pages/Home'",
    """import Home,{CollegeLanding} from './pages/Home'
import CareerIntelligence from './pages/CareerIntelligence'"""
)

source = replace(
    source,
    '<Route path="/" element={<Home/>}/>',
    '''<Route path="/" element={<Home/>}/>
<Route path="/college-intelligence" element={<CollegeLanding/>}/>
<Route path="/career-intelligence" element={<CareerIntelligence/>}/>'''
)

changes[name] = source


name = "frontend/src/components/UI.jsx"
source = read(name)

source = replace(
    source,
    '<Link to="/predict" onClick={()=>setOpen(false)}>Predict admission</Link>',
    '''<Link to="/college-intelligence" onClick={()=>setOpen(false)}>College Intelligence</Link>
<Link to="/career-intelligence" onClick={()=>setOpen(false)}>Career Intelligence</Link>'''
)

changes[name] = source


# ==========================================
# 12. Adapt existing integration verification
# ==========================================

test = old_test.read_text(encoding="utf-8-sig")

test = replace(
    test,
    '    "budget":"Any",\n',
    ""
)

test = regex(
    test,
    r'budget_test = client.post\(.*?'
    r'print\("UNKNOWN_KCET_FEE_CHECKOUT_PROTECTION: PASS"\)',
    '''normal = client.post(coverage_url,json=kcet)
legacy = client.post(
    coverage_url,
    json={**kcet,"budget":"Below 1 lakh"}
)

assert normal.status_code == 200
assert legacy.status_code == 200
assert normal.json() == legacy.json()
assert normal.json()["can_continue"]

assert not any(
    "budget" in key or "fee" in key
    for key in normal.json()
)

print("LEGACY_BUDGET_IGNORED: PASS")

for path in [
    "/career/interests",
    "/career/trends",
    "/career/research-feed"
]:
    response = client.get(base+path)
    assert response.status_code == 200, response.text

feed = client.get(base+"/career/research-feed").json()
assert feed["free_access"] is True
assert feed["payment_required"] is False
assert len(feed["domains"]) == 8

discovery = client.post(
    base+"/career/discover",
    json={"interests":["Artificial Intelligence"]}
)

assert discovery.status_code == 200
assert discovery.json()["pathways"]

assert client.get(
    base+"/admin/career/research-snapshot"
).status_code in (401,403)

print("ANONYMOUS_CAREER_ACCESS: PASS")
print("FREE_BRANCH_DISCOVERY: PASS")
print("ADMIN_RESEARCH_ACCESS_PROTECTED: PASS")'''
)

# Validate authenticated but unpaid users can receive
# personalized career preferences.

test = replace(
    test,
    "reports = []",
    '''preferences = client.get(
    base+"/career/updates/preferences"
)
assert preferences.status_code == 200, preferences.text

print("UNPAID_CAREER_ACCOUNT_ACCESS: PASS")

reports = []'''
)

test = replace(
    test,
    """    assert any(
        row["experimental_estimate"] is not None
        for row in rows
    )
""",
    """    assert result["student_selection_policy"] == (
        "REFERENCE_YEAR_ROUND_EVIDENCE_REQUIRED"
    )

    for row in rows:

        history = row["historical_observations"]

        assert any(
            observation["year"] == data["evidence_year"]
            and observation["round"] == data["round_no"]
            for observation in history
        )

        if len(history) < 2:
            assert row["experimental_estimate"] is None
        else:
            assert row["experimental_estimate"] is not None

    if data["exam"] == "KCET":
        assert any(
            row["experimental_estimate"] is not None
            for row in rows
        )
"""
)

test = regex(
    test,
    r'        if data\["exam"\] == "KCET":\s*'
    r'assert row\["fee_evidence"\] is None\s*'
    r'if data\["exam"\] == "COMEDK":\s*'
    r'assert any\(.*?\n        \)',
    '''        assert "fee_evidence" not in row
        assert "fee_status" not in row
        assert "budget_status" not in row

    assert "annual_budget_inr" not in result
    assert "budget_filter_applied" not in result

    if data["exam"] == "COMEDK":
        assert any(
            row.get("seat_evidence") is not None
            for row in rows
        )
        print("COMEDK_SEAT_EVIDENCE_PRESERVED: PASS")'''
)

test = replace(
    test,
    '    assert "Historical closing rank:" in extracted\n',
    '''    assert "Historical closing rank:" in extracted
    assert "Listed annual fee:" not in extracted
    assert "Fee source:" not in extracted
    assert "Budget:" not in extracted

    print("FEE_FREE_REPORT_PDF:",data["exam"],"PASS")
'''
)

test = replace(
    test,
    '''        "| FEE_EVIDENCE:",sum(
            bool(row["fee_evidence"])
            for row in rows
        ),''',
    '''        "| SEAT_EVIDENCE:",sum(
            bool(row.get("seat_evidence"))
            for row in rows
        ),'''
)

test = replace(
    test,
    'print("UNIFIED_STUDENT_REPORT_V1: PASS")',
    '''print("FEE_FREE_STUDENT_REPORTS: PASS")
print("PRODUCT_SCOPE_V3: PASS")'''
)

compile(test, str(new_test), "exec")

new_test.write_text(test, encoding="utf-8")


# ==========================================
# 13. Validate and back up before installation
# ==========================================

manifest = {}

for name, source in changes.items():

    if name.endswith(".py"):
        compile(source, name, "exec")

    path = root / name

    before = path.read_bytes() if path.exists() else None
    after = source.encode("utf-8")

    if before is not None:
        backup = backup_root / name
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(before)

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

print("PRODUCT_SCOPE_SOURCE_INTEGRATION: PASS")
print("LEGACY_PDF_RENDERER_PRESERVED: PASS")
print("DATABASE_MIGRATION_REQUIRED: NO")
