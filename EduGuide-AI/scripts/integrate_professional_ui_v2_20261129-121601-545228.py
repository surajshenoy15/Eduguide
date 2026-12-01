import sys
import json
import hashlib

from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])
mode = sys.argv[3]

backup = out / "backups"
manifest_path = out / "source-change-manifest.json"

def sha(data):
    return hashlib.sha256(data).hexdigest()

if mode == "rollback":
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    for name, info in manifest.items():
        path = root / name
        actual = sha(path.read_bytes()) if path.exists() else None

        if actual == info["before"]:
            continue

        assert actual == info["after"], (
            "Unexpected external change", name
        )

        if info["before"] is None:
            path.unlink()
        else:
            path.write_bytes((backup / name).read_bytes())

    print("UI_SOURCE_ROLLBACK: PASS")
    sys.exit(0)

changes = {}

def read(name):
    return (root / name).read_text(encoding="utf-8-sig")

def replace(source, old, new):
    assert source.count(old) == 1, (
        "Unexpected source anchor", old[:120]
    )
    return source.replace(old, new)

def create(name, source):
    assert not (root / name).exists(), name
    changes[name] = source

# Verify current product scope before changing UI.

predict = read("frontend/src/pages/Predict.jsx")

assert 'Approximate annual fee budget' not in predict
assert 'form.budget' not in predict

main = read("frontend/src/main.jsx")

assert 'path="/career-intelligence"' in main
assert 'path="/college-intelligence"' in main

print("DUAL_INTELLIGENCE_SCOPE: PASS")

# ==========================================
# 1. Reusable professional UI components
# ==========================================

create(
    "frontend/src/components/DesignSystem.jsx",
    r'''
import React from 'react'
import {Link} from 'react-router-dom'
import {ArrowRight,AlertCircle,Info,LoaderCircle,ExternalLink}
 from 'lucide-react'

export function ProductCard({
 icon:Icon,label,title,description,features,to,action,primary=false
}){
 return <article className="eg-product-card">
  <div className="eg-product-top">
   <div className="eg-icon-tile"><Icon size={27} strokeWidth={1.8}/></div>
   <span className="eg-product-label">{label}</span>
  </div>
  <h2>{title}</h2>
  <p className="eg-description">{description}</p>
  <div className="eg-feature-list">
   {features.map(({icon:FeatureIcon,text})=>
    <div className="eg-feature" key={text}>
     <FeatureIcon size={19} strokeWidth={1.8}/>
     <span>{text}</span>
    </div>)}
  </div>
  <Link className={'btn btn-lg '+(primary?'btn-primary':'btn-outline')}
    to={to}>
   {action}<ArrowRight size={18}/>
  </Link>
 </article>
}

export function PageHeading({eyebrow,title,description,children}){
 return <section className="eg-page-heading">
  <div className="eg-heading-copy">
   <span className="eyebrow">{eyebrow}</span>
   <h1>{title}</h1>
   <p>{description}</p>
  </div>
  {children&&<div className="eg-heading-action">{children}</div>}
 </section>
}

export function Panel({icon:Icon,title,description,children}){
 return <section className="eg-panel">
  <div className="eg-panel-heading">
   {Icon&&<div className="eg-icon-tile small">
    <Icon size={22} strokeWidth={1.8}/>
   </div>}
   <div>
    <h2>{title}</h2>
    {description&&<p>{description}</p>}
   </div>
  </div>
  {children}
 </section>
}

export function StatePanel({title,description,loading=false,error=false}){
 const Icon=loading?LoaderCircle:error?AlertCircle:Info
 return <div className="eg-state" role={error?'alert':'status'}>
  <Icon size={24} className={loading?'spin':''}/>
  <div><strong>{title}</strong>
   {description&&<p>{description}</p>}
  </div>
 </div>
}

export function EvidenceCard({item}){
 const url=typeof item.source_url==='string'&&
 /^https?:\/\//i.test(item.source_url)?item.source_url:null

 return <article className="eg-evidence-card">
  <div className="eg-evidence-meta">
   <span className="eg-tag">{item.kind||'Evidence'}</span>
   <span>{item.source_date||'Date unavailable'}</span>
  </div>
  <h3>{item.title}</h3>
  <p>{item.provider}</p>
  <div className="eg-tags">
   {(item.domains||[]).map(domain=>
    <span className="eg-tag" key={domain}>{domain}</span>)}
  </div>
  {url&&<a className="eg-source-link" href={url}
    target="_blank" rel="noopener noreferrer">
    Original source <ExternalLink size={14}/>
  </a>}
 </article>
}
'''
)

# ==========================================
# 2. Professional public and college pages
# ==========================================

name = "frontend/src/pages/Home.jsx"

assert "export function CollegeLanding()" in read(name)

changes[name] = r'''
import React from 'react'
import {Link} from 'react-router-dom'
import {
 ArrowRight,GraduationCap,BrainCircuit,ChartNoAxesCombined,
 GitCompareArrows,FileText,ShieldCheck,Compass,BookOpen,
 BriefcaseBusiness,CheckCircle2,Database,LockKeyhole,Search
} from 'lucide-react'
import {Header,Footer} from '../components/UI'
import {ProductCard,PageHeading,Panel} from '../components/DesignSystem'

const collegeFeatures=[
 {icon:ChartNoAxesCombined,text:'Historical cutoff and forecasting intelligence'},
 {icon:Search,text:'Personalized college and branch recommendations'},
 {icon:GitCompareArrows,text:'College shortlist and comparison'},
 {icon:FileText,text:'Downloadable personalized admission report'}
]

const careerFeatures=[
 {icon:Compass,text:'Engineering branch and career discovery'},
 {icon:BookOpen,text:'Academic and technology research'},
 {icon:BriefcaseBusiness,text:'Industry and hiring intelligence'},
 {icon:BrainCircuit,text:'Eight technology domains and personalized updates'}
]

export default function Home(){
 return <><Header/><main className="eg-public">
  <div className="shell">
   <PageHeading
    eyebrow="ADMISSION AND CAREER INTELLIGENCE"
    title={<>Build your future.<br/><span>With greater clarity.</span></>}
    description="Engineering admission guidance and career exploration, built around your interests and real-world evidence."
   />

   <div className="eg-products">
    <ProductCard icon={GraduationCap}
     label="Paid personalized reports"
     title="College Intelligence"
     description="Discover suitable engineering colleges and programmes using your KCET or COMEDK rank."
     features={collegeFeatures}
     to="/college-intelligence"
     action="Explore colleges" primary
    />
    <ProductCard icon={BrainCircuit}
     label="Free for everyone"
     title="Career Intelligence"
     description="Explore engineering pathways, technology developments and career opportunities."
     features={careerFeatures}
     to="/career-intelligence"
     action="Explore careers"
    />
   </div>

   <section className="eg-trust-grid" aria-label="Platform principles">
    {[
     [Database,'Evidence-led','Source-linked historical admission guidance'],
     [ShieldCheck,'Transparent','Clear limitations, without admission guarantees'],
     [Compass,'Student-first','Explore your interests before making decisions']
    ].map(([Icon,title,description])=>
     <article className="eg-trust-item" key={title}>
      <Icon size={23}/>
      <div><h3>{title}</h3><p>{description}</p></div>
     </article>)}
   </section>

   <section className="eg-cta">
    <div>
     <h2>Not sure where to begin?</h2>
     <p>Start with free career discovery or explore how admission guidance works.</p>
    </div>
    <Link className="btn btn-outline" to="/guide">
     Read the guide <ArrowRight size={17}/>
    </Link>
   </section>

   <p className="eg-legal-note">
    EduGuide provides independent guidance, not official seat allotment.
    {' '}<Link to="/legal/disclaimer">Important admission disclaimer</Link>.
   </p>
  </div>
 </main><Footer/></>
}

export function CollegeLanding(){
 return <><Header/><main className="eg-public">
  <div className="shell">
   <PageHeading
    eyebrow="COLLEGE INTELLIGENCE"
    title={<>Find the right college.<br/><span>Understand your options.</span></>}
    description="Personalized KCET and COMEDK admission guidance using historical cutoffs, your exact rank and engineering interests."
   >
    <Link className="btn btn-primary btn-lg" to="/predict">
     Start my prediction <ArrowRight size={18}/>
    </Link>
   </PageHeading>

   <div className="eg-two-column">
    <Panel icon={GraduationCap} title="Your admission journey"
     description="Start exploring before signing in or purchasing a report.">
     <div className="eg-steps">
      {[
       ['01','Enter examination details','Rank, category, quota and counselling reference.'],
       ['02','Choose your preferences','Select engineering interests and preferred location.'],
       ['03','Review and unlock','Review your details, verify your email and purchase the report.'],
       ['04','Explore recommendations','Compare programmes and download your personalized report.']
      ].map(([number,title,description])=>
       <div className="eg-step" key={number}>
        <span>{number}</span>
        <div><h3>{title}</h3><p>{description}</p></div>
       </div>)}
     </div>
    </Panel>

    <Panel icon={FileText} title="Your personalized report"
     description="A detailed guide based on available evidence.">
     <div className="eg-feature-list">
      {collegeFeatures.map(({icon:Icon,text})=>
       <div className="eg-feature" key={text}>
        <Icon size={20}/>{text}
       </div>)}
      <div className="eg-feature">
       <CheckCircle2 size={20}/>Access previously purchased reports
      </div>
     </div>
     <div className="info-inline">
      <LockKeyhole size={18}/>
      Personalized college reports require payment.
      Career Intelligence remains free.
     </div>
    </Panel>
   </div>

   <section className="eg-cta">
    <div><h2>Ready to get started?</h2>
     <p>Enter your preferences and check available admission evidence.</p></div>
    <Link className="btn btn-primary" to="/predict">
     Find my colleges <ArrowRight size={17}/>
    </Link>
   </section>

   <p className="eg-legal-note">
    Historical comparisons and experimental estimates do not guarantee admission.
    {' '}<Link to="/legal/disclaimer">Read the disclaimer</Link>.
   </p>
  </div>
 </main><Footer/></>
}
'''

# ==========================================
# 3. Professional Career Intelligence
# ==========================================

name = "frontend/src/pages/CareerIntelligence.jsx"
source = read(name)

# Preserve the already working free OTP login component.
assert source.count("function FreeSignIn(){") == 1
assert source.count("export default function CareerIntelligence(){") == 1

auth_component = source[
    source.index("function FreeSignIn(){"):
    source.index("export default function CareerIntelligence(){")
]

changes[name] = r'''
import React,{useEffect,useState} from 'react'
import {Link} from 'react-router-dom'
import {
 BrainCircuit,BookOpen,ArrowRight,Check,Bell,
 Compass,RefreshCw,Search
} from 'lucide-react'
import {Header,Footer,Button,useAuth} from '../components/UI'
import {PageHeading,Panel,StatePanel,EvidenceCard} from '../components/DesignSystem'
import CareerUpdates from '../components/CareerUpdates'
import {api} from '../lib/api'

''' + auth_component + r'''

const domains=[
 'Artificial Intelligence','Cybersecurity','Semiconductors',
 'Robotics','Software Development','Electric Vehicles',
 'Renewable Energy','Infrastructure'
]

export default function CareerIntelligence(){
 const {user,loading}=useAuth()
 const [interests,setInterests]=useState([])
 const [selected,setSelected]=useState([])
 const [pathways,setPathways]=useState(null)
 const [domain,setDomain]=useState('')
 const [kind,setKind]=useState('')
 const [query,setQuery]=useState('')
 const [feed,setFeed]=useState(null)
 const [trends,setTrends]=useState([])
 const [error,setError]=useState('')
 const [busy,setBusy]=useState(false)
 const [reload,setReload]=useState(0)
 const [visible,setVisible]=useState(12)

 useEffect(()=>{
  let active=true
  api('/career/interests')
   .then(value=>{if(active)setInterests(value)})
   .catch(e=>{if(active)setError(e.message)})
  api('/career/trends')
   .then(value=>{if(active)setTrends(value)})
   .catch(()=>{})
  return ()=>{active=false}
 },[])

 useEffect(()=>{
  let active=true
  setFeed(null)
  setVisible(12)

  api('/career/research-feed?limit=100'+
   (domain?'&domain='+encodeURIComponent(domain):''))
   .then(value=>{if(active)setFeed(value)})
   .catch(()=>{if(active)setFeed({
     status:'UNAVAILABLE',items:[]
   })})

  return ()=>{active=false}
 },[domain,reload])

 useEffect(()=>{setVisible(12)},[kind,query])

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

 const rows=feed?.items||[]
 const kinds=[...new Set(rows.map(item=>item.kind).filter(Boolean))]
 const text=query.trim().toLowerCase()

 const items=rows.filter(item=>
  (!kind||item.kind===kind)&&
  (!text||[item.title,item.provider,...(item.domains||[])]
   .join(' ').toLowerCase().includes(text))
 )

 return <><Header/><main className="eg-public">
  <div className="shell">
   <PageHeading
    eyebrow="FREE CAREER INTELLIGENCE"
    title={<>Explore your interests.<br/><span>Discover your direction.</span></>}
    description="Engineering pathways, source-linked technology research and career developments. No payment required."
   />

   <div className="eg-anchor-nav">
    <a href="#discovery"><Compass size={17}/>Branch discovery</a>
    <a href="#research"><BookOpen size={17}/>Research</a>
    <a href="#updates"><Bell size={17}/>My updates</a>
   </div>

   <div className="eg-section" id="discovery">
    <Panel icon={BrainCircuit} title="Engineering branch discovery"
     description="Select up to five interests or explore all available pathways.">
     <div className="eg-interest-grid">
      {interests.map(item=>
       <button key={item.name} type="button"
        className={'choice-chip '+(selected.includes(item.name)?'selected':'')}
        aria-pressed={selected.includes(item.name)}
        disabled={!selected.includes(item.name)&&selected.length>=5}
        onClick={()=>setSelected(old=>
         old.includes(item.name)?old.filter(x=>x!==item.name):[...old,item.name]
        )}>
        {selected.includes(item.name)&&<Check size={16}/>}
        {item.name}
       </button>)}
     </div>

     <div className="eg-action-row">
      <span className="muted">{selected.length}/5 interests selected</span>
      <Button loading={busy} onClick={discover}>
       Discover pathways <ArrowRight size={17}/>
      </Button>
     </div>

     {error&&<StatePanel error title="Unable to load discovery"
      description={error}/>}

     {pathways&&<>
      <div className="eg-evidence-grid">
       {pathways.pathways.map(item=>
        <article className="eg-evidence-card" key={item.id}>
         <BookOpen size={22}/>
         <h3>{item.label}</h3>
         <p>{item.example_programmes.join(' / ')}</p>
         <div className="eg-tags">
          {item.matched_interests.map(value=>
           <span key={value} className="eg-tag">{value}</span>)}
         </div>
        </article>)}
      </div>
      <p className="eg-legal-note">{pathways.notice}</p>
     </>}
    </Panel>
   </div>

   <div className="eg-section" id="research">
    <Panel icon={BookOpen} title="Technology intelligence"
     description="Explore available academic research, industry developments and dated hiring evidence.">

     <div className="eg-filter-bar">
      <label>
       <span>Technology domain</span>
       <select className="input select" value={domain}
        onChange={e=>{setDomain(e.target.value);setKind('')}}>
        <option value="">All domains</option>
        {(feed?.domains?.length?feed.domains:domains).map(value=>
         <option key={value}>{value}</option>)}
       </select>
      </label>

      <label>
       <span>Evidence type</span>
       <select className="input select" value={kind}
        onChange={e=>setKind(e.target.value)}>
        <option value="">All evidence types</option>
        {kinds.map(value=><option key={value}>{value}</option>)}
       </select>
      </label>

      <label>
       <span>Search evidence</span>
       <div className="eg-search">
        <Search size={17}/>
        <input className="input" value={query}
         onChange={e=>setQuery(e.target.value)}
         placeholder="Search titles and sources"/>
       </div>
      </label>

      <button type="button" className="btn btn-outline"
       onClick={()=>setReload(old=>old+1)}>
       <RefreshCw size={16}/> Refresh
      </button>
     </div>

     {!feed?
      <StatePanel loading title="Loading research evidence"/>:
      items.length===0?
      <StatePanel title="No matching evidence available"
       description={'Research status: '+feed.status}/>:<>
       <div className="eg-result-meta">
        Showing {Math.min(visible,items.length)} of {items.length} loaded records
       </div>
       <div className="eg-evidence-grid">
        {items.slice(0,visible).map(item=>
         <EvidenceCard key={item.evidence_id||item.source_url} item={item}/>)}
       </div>
       {items.length>visible&&<div className="eg-action-row">
        <Button variant="outline" onClick={()=>setVisible(v=>v+12)}>
         Load more research
        </Button>
       </div>}
      </>}

     <p className="eg-legal-note">
      Source metadata is experimental and does not establish future employment outcomes.
     </p>
    </Panel>
   </div>

   {trends.length>0&&<Panel icon={Compass} title="Technology pathways"
    description="Explore published and illustrative technology topics.">
    <div className="eg-evidence-grid">
     {trends.map(item=>
      <article className="eg-evidence-card" key={item.id}>
       <span className="eg-tag">{item.is_demo?'Illustrative topic':'Published topic'}</span>
       <h3>{item.technology}</h3>
       <p>{item.summary}</p>
       {!item.is_demo&&item.source_url&&
        /^https?:\/\//i.test(item.source_url)&&
        <a className="eg-source-link" href={item.source_url}
         target="_blank" rel="noopener noreferrer">Original source</a>}
      </article>)}
    </div>
   </Panel>}

   <div className="eg-section" id="updates">
    <Panel icon={Bell} title="Personalized career updates"
     description="Save interests and follow relevant technology developments for free.">
     {loading?<StatePanel loading title="Checking account"/>:
      user?.role==='student'?<CareerUpdates key={user.id}/>:
      !user?<div className="eg-auth-card"><FreeSignIn/></div>:
      <StatePanel title="Student account required for personalized updates"/>}
    </Panel>
   </div>

   <section className="eg-cta">
    <div><h2>Looking for admission guidance?</h2>
     <p>Explore our separate College Intelligence service.</p></div>
    <Link className="btn btn-outline" to="/college-intelligence">
     College Intelligence <ArrowRight size={17}/>
    </Link>
   </section>
  </div>
 </main><Footer/></>
}
'''

# ==========================================
# 4. Improve navigation
# ==========================================

name = "frontend/src/components/UI.jsx"
source = read(name)

source = replace(
    source,
    "import {Link,useNavigate} from 'react-router-dom'",
    "import {Link,NavLink,useNavigate} from 'react-router-dom'"
)

for path, label in [
    ("/college-intelligence","College Intelligence"),
    ("/career-intelligence","Career Intelligence"),
    ("/guide","How to use"),
    ("/mentors","Mentors"),
    ("/my-predictions","My predictions")
]:
    old = (
        '<Link to="'+path+
        '" onClick={()=>setOpen(false)}>'+
        label+'</Link>'
    )

    new = old.replace("<Link ","<NavLink ").replace(
        "</Link>","</NavLink>"
    )

    source = replace(source,old,new)

source = replace(
    source,
    'aria-label="Toggle menu" onClick',
    'aria-label="Toggle menu" aria-expanded={open} onClick'
)

# Simple headers do not have expandable navigation.
source = replace(
    source,
    '<button className="icon-btn mobile-menu"',
    '{!simple&&<button className="icon-btn mobile-menu"'
)

source = replace(
    source,
    '{open?<X size={21}/>:<Menu size={21}/>}</button>',
    '{open?<X size={21}/>:<Menu size={21}/>}</button>}'
)

changes[name] = source

# ==========================================
# 5. Shared responsive stylesheet
# ==========================================

create(
    "frontend/src/styles/professional-v2.css",
    r'''
:root{
 --eg-primary:#087a4c;
 --eg-primary-dark:#075c3b;
 --eg-text:#16251e;
 --eg-muted:#57685e;
 --eg-border:#e0e8e2;
 --eg-surface:#fff;
 --eg-background:#f8faf8;
 --eg-radius:16px;
 --eg-space:8px;
 --eg-shadow:0 8px 30px rgba(22,52,35,.045);
}

.eg-public{
 background:var(--eg-background);
 min-height:75vh;
 padding-bottom:64px;
 color:var(--eg-text);
}

.eg-public h1,.eg-public h2,.eg-public h3,
.eg-public p{overflow-wrap:anywhere}

.eg-public p{line-height:1.75;color:var(--eg-muted)}
.eg-public .eyebrow{margin-bottom:16px}
.eg-page-heading{
 display:flex;
 justify-content:space-between;
 align-items:flex-end;
 gap:32px;
 padding:72px 0 40px;
}
.eg-heading-copy{max-width:850px;min-width:0}
.eg-page-heading h1{
 font-size:clamp(34px,4.5vw,58px);
 line-height:1.13;
 letter-spacing:-.055em;
 margin:0 0 20px;
}
.eg-page-heading h1 span{color:var(--eg-primary)}
.eg-page-heading p{
 max-width:680px;
 font-size:16px;
 margin:0;
}
.eg-heading-action{flex-shrink:0}

.eg-products,.eg-two-column{
 display:grid;
 grid-template-columns:repeat(2,minmax(0,1fr));
 gap:24px;
 align-items:stretch;
}
.eg-product-card,.eg-panel,.eg-evidence-card{
 background:var(--eg-surface);
 border:1px solid var(--eg-border);
 border-radius:var(--eg-radius);
 box-shadow:var(--eg-shadow);
 min-width:0;
}
.eg-product-card{
 display:flex;
 flex-direction:column;
 align-items:stretch;
 padding:32px;
 gap:18px;
}
.eg-product-card h2{
 font-size:clamp(23px,2.4vw,30px);
 margin:0;
 letter-spacing:-.04em;
}
.eg-product-top{
 display:flex;
 align-items:center;
 justify-content:space-between;
 gap:12px;
}
.eg-product-label{
 color:var(--eg-primary-dark);
 font-size:12px;
 font-weight:700;
 text-align:right;
}
.eg-icon-tile{
 width:56px;height:56px;
 flex:none;
 display:grid;place-items:center;
 border-radius:14px;
 background:#eaf6ef;
 color:var(--eg-primary);
}
.eg-icon-tile.small{width:44px;height:44px}
.eg-description{margin:0;font-size:15px}
.eg-feature-list{
 display:grid;
 align-content:start;
 gap:16px;
 padding:20px 0;
 border-top:1px solid var(--eg-border);
}
.eg-feature{
 display:flex;gap:12px;align-items:flex-start;
 font-size:14px;line-height:1.6;
}
.eg-feature svg{
 color:var(--eg-primary);
 flex-shrink:0;
 margin-top:2px;
}
.eg-product-card>.btn{
 margin-top:auto;
 width:100%;
 justify-content:space-between;
 white-space:normal;
}
.eg-trust-grid{
 display:grid;
 grid-template-columns:repeat(3,minmax(0,1fr));
 gap:24px;
 padding:32px 0;
}
.eg-trust-item{
 display:flex;align-items:flex-start;gap:14px;
 padding:16px 0;
}
.eg-trust-item svg{color:var(--eg-primary);flex-shrink:0}
.eg-trust-item h3{font-size:15px;margin:0 0 6px}
.eg-trust-item p{font-size:13px;margin:0}
.eg-cta{
 display:flex;align-items:center;
 justify-content:space-between;
 gap:24px;
 margin:24px 0;
 padding:28px 32px;
 background:#eaf6ef;
 border:1px solid #d7e9dd;
 border-radius:var(--eg-radius);
}
.eg-cta h2{font-size:24px;margin:0 0 8px}
.eg-cta p{margin:0;font-size:14px}
.eg-legal-note{font-size:12px;margin:20px 0 0}
.eg-legal-note a{text-decoration:underline;color:var(--eg-primary)}

.eg-panel{padding:28px;margin-bottom:0}
.eg-panel-heading{
 display:flex;align-items:flex-start;gap:16px;
 margin-bottom:24px;
}
.eg-panel-heading h2{font-size:23px;margin:0 0 6px}
.eg-panel-heading p{font-size:14px;margin:0}
.eg-panel-heading>div:last-child{min-width:0}
.eg-section{margin:24px 0;scroll-margin-top:100px}
.eg-steps{display:grid;gap:20px}
.eg-step{display:flex;gap:16px;align-items:flex-start}
.eg-step>span{
 display:grid;place-items:center;flex:none;
 width:36px;height:36px;background:#eaf6ef;
 border-radius:10px;font-weight:750;color:var(--eg-primary);
}
.eg-step h3{margin:0 0 4px;font-size:16px}
.eg-step p{margin:0;font-size:13px}

.eg-anchor-nav{
 display:flex;flex-wrap:wrap;gap:10px;
 padding:12px;background:#fff;
 border:1px solid var(--eg-border);
 border-radius:12px;
}
.eg-anchor-nav a{
 display:flex;align-items:center;gap:8px;
 padding:10px 14px;font-weight:650;font-size:13px;
 border-radius:8px;
}
.eg-anchor-nav a:hover{background:#eaf6ef;color:var(--eg-primary)}
.eg-interest-grid{
 display:grid;
 grid-template-columns:repeat(auto-fit,minmax(180px,1fr));
 gap:12px;
}
.eg-interest-grid .choice-chip{
 min-height:48px;white-space:normal;padding:12px;
 justify-content:center;text-align:center;
}
.eg-action-row{
 display:flex;align-items:center;
 justify-content:space-between;gap:16px;
 margin:20px 0;
}
.eg-filter-bar{
 display:grid;
 grid-template-columns:1fr 1fr 1.3fr auto;
 gap:12px;align-items:end;margin:0 0 24px;
}
.eg-filter-bar label{display:grid;gap:8px;min-width:0}
.eg-filter-bar label>span{font-size:12px;font-weight:700}
.eg-filter-bar>.btn{min-height:47px}
.eg-search{position:relative}
.eg-search svg{
 position:absolute;top:15px;left:12px;color:var(--eg-muted);
 pointer-events:none;
}
.eg-search input{padding-left:38px}
.eg-evidence-grid{
 display:grid;
 grid-template-columns:repeat(3,minmax(0,1fr));
 gap:16px;
}
.eg-evidence-card{
 padding:20px;display:flex;flex-direction:column;
 gap:12px;box-shadow:none;
}
.eg-evidence-card>svg{color:var(--eg-primary)}
.eg-evidence-card h3{
 font-size:16px;letter-spacing:-.025em;line-height:1.5;margin:0;
}
.eg-evidence-card p{font-size:13px;margin:0}
.eg-evidence-meta{
 display:flex;justify-content:space-between;
 flex-wrap:wrap;gap:8px;align-items:center;
 font-size:11px;color:var(--eg-muted);
}
.eg-tags{display:flex;flex-wrap:wrap;gap:6px}
.eg-tag{
 background:#f0f5f1;color:#405b4a;
 padding:5px 9px;border-radius:6px;
 font-size:11px;font-weight:650;
}
.eg-source-link{
 display:flex;align-items:center;gap:6px;
 font-size:13px;font-weight:700;
 color:var(--eg-primary);margin-top:auto;padding-top:8px;
}
.eg-source-link:hover{text-decoration:underline}
.eg-result-meta{
 margin-bottom:16px;color:var(--eg-muted);font-size:13px;
}
.eg-state{
 display:flex;align-items:flex-start;gap:16px;
 border:1px dashed var(--eg-border);
 padding:24px;margin:16px 0;
 background:#f8faf8;border-radius:12px;
}
.eg-state svg{flex:none;color:var(--eg-primary)}
.eg-state p{margin:6px 0 0;font-size:13px}
.eg-auth-card{max-width:480px}
.eg-auth-card form{display:grid;gap:14px}
.eg-auth-card h3,.eg-auth-card p{margin:0}
.eg-auth-card label{font-size:13px;font-weight:700}
.eg-public .btn:focus-visible,
.eg-public a:focus-visible,
.eg-public button:focus-visible,
.eg-public input:focus-visible,
.eg-public select:focus-visible{
 outline:3px solid #86c7a5;
 outline-offset:3px;
}

/* Shared header and existing student components. */
.site-header .nav{gap:20px}
.site-header .nav-links{gap:20px}
.site-header .nav-links a{
 padding:10px 0;
 line-height:1.4;
}
.site-header .nav-links a.active{
 color:var(--eg-primary);
 text-decoration:underline;
 text-underline-offset:7px;
 text-decoration-thickness:2px;
}
.journey-card,.report-page .method-card,.compare-card,
.history-row,.chat-thread{
 border-radius:var(--eg-radius);
}
.journey-content .input{min-height:48px}
.journey-content .form-grid{align-items:start}
.journey-content .choice-chip{min-height:44px}
.journey-content .field-label{font-size:13px}
.report-page .college-row{gap:16px}
.report-page .college-data{min-width:0;overflow-wrap:anywhere}
.report-page .college-data p{line-height:1.65}
.report-page .report-title-actions{flex-wrap:wrap}
.compare-overflow{max-width:100%;overflow-x:auto}
.compare-table td,.compare-table th{
 vertical-align:top;line-height:1.6;
}
.chat-compose textarea{line-height:1.65}
.eg-public .admin-panel{max-width:100%}

@media(max-width:1050px){
 .eg-evidence-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
 .eg-filter-bar{grid-template-columns:repeat(2,minmax(0,1fr))}
 .site-header .nav-hint{display:none}
}

@media(max-width:900px){
 .site-header .nav-links:not(.open){display:none}
 .site-header .mobile-menu{display:inline-grid}
 .site-header .nav-links.open{
  display:flex;
  position:absolute;top:100%;left:0;right:0;
  flex-direction:column;align-items:stretch;gap:4px;
  background:white;padding:16px 24px;
  box-shadow:var(--eg-shadow);
  border-bottom:1px solid var(--eg-border);
 }
 .site-header .nav-links.open a{padding:12px}
 .site-header .nav-actions>.btn{display:none}
 .eg-page-heading{align-items:flex-start;flex-direction:column}
}

@media(max-width:700px){
 .eg-public .shell{width:calc(100% - 32px)}
 .eg-public{padding-bottom:32px}
 .eg-page-heading{padding:40px 0 24px;gap:20px}
 .eg-page-heading p{font-size:14px}
 .eg-products,.eg-two-column,.eg-trust-grid,
 .eg-evidence-grid{grid-template-columns:minmax(0,1fr)}
 .eg-products,.eg-two-column{gap:16px}
 .eg-product-card,.eg-panel{padding:20px}
 .eg-trust-grid{gap:8px;padding:20px 0}
 .eg-filter-bar{grid-template-columns:minmax(0,1fr)}
 .eg-cta{align-items:flex-start;flex-direction:column;padding:24px}
 .eg-action-row{align-items:stretch;flex-direction:column}
 .eg-action-row .btn,.eg-heading-action,.eg-heading-action .btn,
 .eg-cta .btn{width:100%;white-space:normal}
 .eg-interest-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
 .eg-interest-grid .choice-chip{font-size:12px}
}

@media(max-width:380px){
 .eg-interest-grid{grid-template-columns:minmax(0,1fr)}
 .eg-product-top{align-items:flex-start}
 .eg-product-card{padding:16px}
}

@media(prefers-reduced-motion:reduce){
 .eg-public *,.eg-public *::before,.eg-public *::after{
  scroll-behavior:auto!important;
  transition:none!important;
  animation:none!important;
 }
}
'''
)

# ==========================================
# 6. Connect design system and update UI kit
# ==========================================

name = "frontend/src/main.jsx"
source = read(name)

source = replace(
    source,
    "import './styles/main.css'",
    """import './styles/main.css'
import './styles/professional-v2.css'"""
)

changes[name] = source

name = "frontend/src/pages/UIKit.jsx"
source = read(name)

source = replace(
    source,
    "DESIGN SYSTEM V1.0",
    "DESIGN SYSTEM V2.0"
)

source = replace(
    source,
    "import React,{useState} from 'react'",
    """import React,{useState} from 'react'
import {Panel,StatePanel} from '../components/DesignSystem'"""
)

source = replace(
    source,
    '<Modal open={modal}',
    '''<div className="kit-section">
      <h2>Product design system</h2>
      <Panel icon={BookOpenPlaceholder} title="Reusable information panel"
        description="Consistent hierarchy, spacing and accessibility.">
        <StatePanel title="No matching records"
          description="Try a different selection."/>
        <StatePanel loading title="Loading research evidence"/>
      </Panel>
    </div><Modal open={modal}'''
)

source = source.replace("icon={BookOpenPlaceholder}","icon={Info}")

changes[name] = source

# ==========================================
# 7. Transactional source backup and install
# ==========================================

manifest={}

for name, source in changes.items():
    path=root/name
    old=path.read_bytes() if path.exists() else None
    new=source.encode("utf-8")

    if old is not None:
        target=backup/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(old)

    manifest[name]={
        "before":sha(old) if old is not None else None,
        "after":sha(new)
    }

manifest_path.write_text(
    json.dumps(manifest,indent=2),encoding="utf-8"
)

for name, source in changes.items():
    path=root/name
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.encode("utf-8"))
    print("UI_PATCHED:",name)

assert all(name.startswith("frontend/") for name in changes)

print("PROFESSIONAL_UI_SOURCE: PASS")
print("BACKEND_SOURCE_MODIFIED: NO")
print("FEE_FREE_SCOPE_PRESERVED: PASS")
