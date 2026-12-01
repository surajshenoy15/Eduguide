import './career-layout-v608.css'
import CareerRoadmap from '../components/CareerRoadmap'
import CareerMarket from '../components/CareerMarket'
import CareerOpportunities from '../components/CareerOpportunities'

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



const domains=[
 'Artificial Intelligence','Cybersecurity','Semiconductors',
 'Robotics','Software Development','Electric Vehicles',
 'Renewable Energy','Infrastructure'
]


function CareerWorkspace(){
 const [active,setActive]=useState('opportunities')
 const [visited,setVisited]=useState(['opportunities'])

 const views=[
  ['opportunities','Opportunities',Compass,CareerOpportunities],
  ['roadmap','Career roadmap',BrainCircuit,CareerRoadmap],
  ['market','Hiring insights',BookOpen,CareerMarket]
 ]

 function selectView(value){
  setActive(value)
  setVisited(old=>old.includes(value)?old:[...old,value])
 }

 return <section className="eg-career-workspace">
  <div className="eg-career-view-nav"
       role="group" aria-label="Career Intelligence views">
   {views.map(([value,label,Icon])=>
    <button type="button"
     key={value}
     aria-pressed={active===value}
     onClick={()=>selectView(value)}>
     <Icon size={20}/>
     <span>{label}</span>
    </button>
   )}
  </div>

  {views.map(([value,label,Icon,Component])=>
   visited.includes(value)&&
    <div key={value} hidden={active!==value}>
     <Component/>
    </div>
  )}
 </section>
}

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

 return <><Header/><main data-eg-career-ui="v615" className="eg-public eg-career-v608">
  <div className="shell">
   <PageHeading
    eyebrow="FREE CAREER INTELLIGENCE"
    title={<>Explore your interests.<br/>
    <CareerWorkspace/>
<span>Discover your direction.</span></>}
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

import "./career-layout-v615.css";

import "./career-responsive-v617.css";
