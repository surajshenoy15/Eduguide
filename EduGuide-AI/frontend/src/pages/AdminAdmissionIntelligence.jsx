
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
