
import React,{useEffect,useState} from 'react'
import {BrainCircuit,Route,ExternalLink} from 'lucide-react'
import {api} from '../lib/api'

export default function CareerRoadmap(){

 const [domain,setDomain]=useState('Software Engineering')
 const [data,setData]=useState(null)
 const [domains,setDomains]=useState(['Software Engineering'])
 const [loading,setLoading]=useState(true)
 const [error,setError]=useState(false)

 useEffect(()=>{
  let active=true

  setLoading(true)
  setError(false)

  api('/career/roadmap?domain='+encodeURIComponent(domain))
   .then(value=>{
    if(active){
     setData(value)
     setDomains(value.domains)
    }
   })
   .catch(()=>{if(active)setError(true)})
   .finally(()=>{if(active)setLoading(false)})

  return ()=>{active=false}
 },[domain])

 const sections=[
  ['Jobs',data?.jobs],
  ['Internships',data?.internships],
  ['Technology news',data?.news],
  ['Academic research',data?.research]
 ]

 return <section className="career-hub">

  <div className="career-hub-heading">
   <div>
    <span className="career-free-tag">FREE CAREER INTELLIGENCE</span>
    <h2>Explore your career roadmap</h2>
    <p>Learning priorities grounded in employer evidence.</p>
   </div>
   <BrainCircuit size={28}/>
  </div>

  <label>
   Engineering domain
   <select className="input" value={domain}
    onChange={e=>setDomain(e.target.value)}>
    {domains.map(name=>
     <option key={name} value={name}>{name}</option>
    )}
   </select>
  </label>

  {loading?<p>Loading career evidence...</p>
   :error?<p>Career intelligence is temporarily unavailable.</p>
   :data&&<>

    <div className="career-hub-results"
     style={{marginTop:20}}>

     <article className="career-result-card">
      <h3>{data.market.indian_listings} Indian listings</h3>
      <p>{data.market.employers} represented employers</p>
      <strong>
       {data.market.career_stages.entry_level||0} entry-level listings
      </strong>
     </article>

     <article className="career-result-card">
      <h3>{data.sample_size} sampled descriptions</h3>
      <p>From {data.sample_employers} employers</p>
      <small>
       {data.roadmap_mode==='LOCAL_AI_VALIDATED'
        ?`Sequenced by local AI: ${data.ai_model}`
        :data.roadmap_mode==='EVIDENCE_ORDERED'
        ?'Evidence-ordered learning priorities'
        :'Insufficient skill evidence'}
      </small>
     </article>
    </div>

    <h3 style={{marginTop:24}}>
     <Route size={20}/> Learning sequence
    </h3>

    {!data.learning_steps.length&&
     <p>
      There is not enough employer skill evidence for this
      domain yet. Explore the available jobs and research below.
     </p>}

    <div className="career-hub-results">
     {data.learning_steps.map(step=>
      <article className="career-result-card" key={step.skill}>
       <span className="career-result-type">
        STEP {step.step}
       </span>
       <h3>{step.skill}</h3>
       <p>
        Mentioned in {step.mentions} sampled listings
       </p>
       <small>
        {step.qualification_mentions} qualification mentions
       </small>
       <ol style={{paddingLeft:20}}>
        {step.activities.map(activity=>
         <li key={activity}>{activity}</li>
        )}
       </ol>
       {step.evidence.map(row=>
        <a key={row.source_url}
         className="eg-source-link"
         href={row.source_url}
         target="_blank" rel="noopener noreferrer">
         {row.provider}: {row.title}
        </a>
       )}
      </article>
     )}
    </div>

    {sections.map(([label,section])=>
     <div key={label} style={{marginTop:24}}>
      <h3>{label} ({section?.total||0})</h3>
      {!section?.items?.length&&
       <p className="muted">No matching evidence available.</p>}
      <div className="career-hub-results">
       {(section?.items||[]).map(row=>
        <article className="career-result-card" key={row.source_url}>
         <h3>{row.title}</h3>
         <strong>{row.provider}</strong>
         {row.location&&<p>{row.location}</p>}
         {row.source_date&&<small>
          Source date: {row.source_date.slice(0,10)}
         </small>}
         <a className="eg-source-link"
          href={row.source_url}
          target="_blank" rel="noopener noreferrer">
          View original source <ExternalLink size={14}/>
         </a>
        </article>
       )}
      </div>
     </div>
    )}

    <p className="micro">{data.notice}</p>

   </>}

 </section>
}
