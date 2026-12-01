
import React,{useEffect,useState} from 'react'
import {ChartNoAxesCombined,BriefcaseBusiness,Code2} from 'lucide-react'
import {api} from '../lib/api'

export default function CareerMarket(){

 const [data,setData]=useState(null)
 const [error,setError]=useState(false)

 useEffect(()=>{
  let active=true

  api('/career/market-intelligence')
   .then(value=>{if(active)setData(value)})
   .catch(()=>{if(active)setError(true)})

  return ()=>{active=false}
 },[])

 return <section className="career-hub">
  <div className="career-hub-heading">
   <div>
    <span className="career-free-tag">INDIA CAREER INTELLIGENCE</span>
    <h2>Skills and hiring insights</h2>
    <p>Explore observed employer requirements and opportunities.</p>
   </div>
   <ChartNoAxesCombined size={28}/>
  </div>

  {error?<p>Market evidence is temporarily unavailable.</p>
   :!data?<p>Loading market evidence...</p>:<>

   <div className="career-hub-results">

    <article className="career-result-card">
     <BriefcaseBusiness size={22}/>
     <h3>{data.listings} Indian listings</h3>
     <p>Across {data.employer_count} represented employers</p>
     <strong>
      {data.career_stages.entry_level||0} entry-level listings
     </strong>
     <p>{data.career_stages.internship||0} internships</p>
    </article>

    <article className="career-result-card">
     <Code2 size={22}/>
     <h3>{data.skill_sample_size} job descriptions analyzed</h3>
     <p>Across {data.skill_sample_employers} employers</p>
     <small>
      Skill analysis uses a bounded, non-representative sample.
     </small>
    </article>

   </div>

   <h3 style={{marginTop:24}}>Employers in the collected inventory</h3>

   <div className="career-hub-results">
    {data.top_employers.map(row=>
     <article key={row.name} className="career-result-card">
      <strong>{row.name}</strong>
      <p>{row.count} collected listings</p>
     </article>
    )}
   </div>

   <h3 style={{marginTop:24}}>Technical skills mentioned</h3>

   {!data.skills.length&&
    <p>No qualification evidence has been collected yet.</p>}

   <div className="career-hub-results">
    {data.skills.map(skill=>
     <article className="career-result-card" key={skill.name}>
      <h3>{skill.name}</h3>
      <p>{skill.mentions} sampled listings mention this skill</p>

      <div role="img" aria-label={`${skill.mentions} skill mentions`}
       style={{
        height:8,background:'#e5eee8',borderRadius:6
       }}>
       <div style={{
        height:8,background:'#087a4c',borderRadius:6,
        width:`${100*skill.mentions/Math.max(1,data.skill_sample_size)}%`
       }}/>
      </div>

      <small>
       {skill.qualification_mentions} mentions in qualifications
      </small>

      {skill.evidence.map(row=>
       <a key={row.source_url}
        href={row.source_url}
        target="_blank"
        rel="noopener noreferrer"
        className="eg-source-link">
        {row.provider}: {row.title}
       </a>
      )}
     </article>
    )}
   </div>

   <p className="micro">{data.notice}</p>

  </>}
 </section>
}
