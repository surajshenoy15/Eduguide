
import React,{useEffect,useState} from 'react'
import {
 BriefcaseBusiness,GraduationCap,Newspaper,FlaskConical,
 Search,MapPin,RefreshCw,ExternalLink,Clock
} from 'lucide-react'
import {api} from '../lib/api'
import './career-opportunities.css'

const tabs=[
 ['job','Engineering jobs',BriefcaseBusiness],
 ['internship','Internships',GraduationCap],
 ['news','Technology news',Newspaper],
 ['research','Academic research',FlaskConical]
]

export default function CareerOpportunities(){

 const [kind,setKind]=useState('job')
 const [domain,setDomain]=useState('')
 const [query,setQuery]=useState('')
 const [location,setLocation]=useState('India')
 const [stage,setStage]=useState('fresher')
 const [page,setPage]=useState(0)
 const [reload,setReload]=useState(0)
 const [data,setData]=useState(null)
 const [loading,setLoading]=useState(true)
 const [error,setError]=useState('')

 const limit=24

 function filter(setter,value){
  setter(value)
  setPage(0)
 }

 useEffect(()=>{

  let active=true
  let retry
  setLoading(true)
  setError('')

  const params=new URLSearchParams({
   kind,
   query,
   location:['job','internship'].includes(kind)?location:'',
   offset:String(page*limit),
   limit:String(limit)
  })

  if(domain)params.set('domain',domain)
  if(stage&&['job','internship'].includes(kind))params.set('stage',stage)

  const timer=setTimeout(()=>{

   api('/career/opportunities?'+params.toString())
    .then(value=>{
     if(active)setData(value)
     if(active&&value?.collecting&&!value?.items?.length){
      retry=setTimeout(()=>setReload(x=>x+1),8000)
     }
    })
    .catch(()=>{
     if(active){
      setData(null)
      setError('Career evidence is temporarily unavailable.')
     }
    })
    .finally(()=>{
     if(active)setLoading(false)
    })

  },250)

  return ()=>{
   active=false
   clearTimeout(timer)
   clearTimeout(retry)
  }

 },[kind,domain,query,location,stage,page,reload])

 return <section className="career-hub">

  <div className="career-hub-heading">
   <div>
    <span className="career-free-tag">FREE ACCESS</span>
    <h2>Career opportunities, news and research</h2>
    <p>Fresher jobs and internships in India from official employer job boards. Senior roles are filtered out.</p>
   </div>

   <button type="button"
    className="btn btn-outline btn-sm"
    onClick={()=>setReload(x=>x+1)}>
    <RefreshCw size={16}/> Reload results
   </button>
  </div>

  <div className="career-hub-tabs">
   {tabs.map(([value,label,Icon])=>
    <button type="button" key={value}
     aria-pressed={kind===value}
     className={kind===value?'active':''}
     onClick={()=>{
      setStage(value==='job'?'fresher':'')
      filter(setKind,value)
     }}>
     <Icon size={20}/>
     <span>{label}</span>
     <strong>{data?.counts?.[value]??'-'}</strong>
    </button>
   )}
  </div>

  <div className="career-hub-filters">

   <label>
    Search
    <div className="career-search">
     <Search size={17}/>
     <input value={query}
      placeholder="Role, company, author, DOI or keyword"
      onChange={e=>filter(setQuery,e.target.value)}/>
    </div>
   </label>

   <label>
    Engineering domain
    <select className="input" value={domain}
     onChange={e=>filter(setDomain,e.target.value)}>
     <option value="">All domains</option>
     {(data?.domains||[]).map(name=>
      <option key={name} value={name}>{name}</option>
     )}
    </select>
   </label>

   {['job','internship'].includes(kind)&&<label>
    Career stage
    <select className="input" value={stage}
     onChange={e=>filter(setStage,e.target.value)}>
     <option value="fresher">Freshers &amp; graduates</option>
     <option value="">All fresher-suitable roles</option>
     <option value="internship">Internships</option>
     <option value="apprenticeship">Apprenticeships</option>
     <option value="unspecified">Level not specified</option>
    </select>
   </label>}

   {['job','internship'].includes(kind)&&<label>
    Location
    <div className="career-search">
     <MapPin size={17}/>
     <input value={location}
      placeholder="India, Bengaluru, remote..."
      onChange={e=>filter(setLocation,e.target.value)}/>
    </div>
   </label>}

  </div>

  {data&&<div className="career-hub-status">
   <span>
    {data.successful_sources} successful sources
   </span>
   <span>
    {data.failed_sources} unavailable sources
    </span>
    <span>
     {data.cached_sources||0} cached research queries
   </span>
   <span>
    Last collection: {data.last_collection
     ?new Date(data.last_collection).toLocaleString()
     :'Not yet collected'}
   </span>
  </div>}

  {loading?<p role="status">Loading career evidence...</p>
   :error?<p role="alert">{error}</p>
   :<>

   <p className="muted">
    {data?.total||0} matching results
   </p>

   {!data?.items?.length&&(data?.collecting
    ?<p role="status">Collecting the latest jobs from employer boards — this takes about a minute on first start…</p>
    :<p>No matching opportunities right now. Try another domain, location or stage.</p>)}

   <div className="career-hub-results">
    {(data?.items||[]).map(item=>
     <article key={item.id} className="career-result-card">

      <span className="career-result-type">
       {item.kind==='job'?'Job opening':
        item.kind==='internship'?'Internship':item.kind==='research'?'Research paper':'News'}
      </span>

      <h3>{item.title}</h3>
      <strong>{item.provider}</strong>

      {item.kind==='research'&&<>
       {item.venue&&<p>{item.venue}</p>}
       {item.publisher&&<small>{item.publisher}</small>}
       {item.authors?.length>0&&
        <small>Authors: {item.authors.join(', ')}</small>}
       <small>{item.publication_type}</small>
       <small>DOI: {item.doi}</small>
      </>}

      {['job','internship'].includes(item.kind)&&<small>
       {{
        internship:'Internship',
        apprenticeship:'Apprenticeship',
        entry_level:'Entry-level / graduate',
        experienced:'Experienced',
        unspecified:'Experience level not specified'
       }[item.career_stage]||'Experience level not specified'}
      </small>}

      {item.location&&<p>
       <MapPin size={14}/> {item.location}
      </p>}

      <p className="career-result-date">
       <Clock size={14}/>
       {item.publication_date
        ?`Published: ${item.publication_date}`
        :item.source_date
        ?`${item.source_date_type||'Source date'}: ${new Date(item.source_date).toLocaleDateString()}`
        :'Publication date unavailable'}
      </p>

      <div className="eg-tags">
       {item.domains.map(name=>
        <span className="eg-tag" key={name}>{name}</span>
       )}
      </div>

      <small>
       Collected {new Date(item.observed_at).toLocaleString()}
      </small>

      <a className="eg-source-link"
       href={item.source_url}
       target="_blank"
       rel="noopener noreferrer">
       {item.kind==='research'
        ?'View publication / DOI':
        item.kind==='news'
        ?'Read original article':
         item.source_url_type==='source_record'
          ?'View official source record':'View official listing'}
       <ExternalLink size={15}/>
      </a>

      {item.career_page&&
       item.source_url_type==='source_record'&&
       <a className="eg-source-link"
        href={item.career_page}
        target="_blank"
        rel="noopener noreferrer">
        Employer careers page <ExternalLink size={14}/>
       </a>}

     </article>
    )}
   </div>

   <div className="career-pagination">
    <button className="btn btn-outline btn-sm"
     disabled={page===0}
     onClick={()=>setPage(x=>Math.max(0,x-1))}>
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

  <p className="micro">{data?.notice}</p>
  {kind==='research'&&<p className="micro">
   Research metadata is source-linked. Publication does
   not independently establish scientific validity,
   commercial adoption or future career demand.
   Full-text access depends on the publisher.
  </p>}

 </section>
}
