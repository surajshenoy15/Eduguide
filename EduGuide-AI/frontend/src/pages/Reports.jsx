import React,{useEffect,useState} from 'react'
import {Link,useParams,useNavigate} from 'react-router-dom'
import {ArrowLeft,ArrowRight,BookOpen,ChevronDown,ChevronRight,Check,Download,FileClock,FileText,GraduationCap,Info,Lightbulb,Search,ShieldCheck,Sparkles,Bookmark,CheckCircle2,Mail} from 'lucide-react'
import {Header,Loader,Button,notify,Skeleton,useAuth} from '../components/UI'
import ShortlistCompare from './ShortlistCompare'
import {api,formatRank,formatDate} from '../lib/api'

const FIT={historically_within:{label:'Safer historical fit',className:'fit-good'},near_historical_cutoff:{label:'Target historical fit',className:'fit-mid'},historically_above:{label:'Reach historical fit',className:'fit-low'}}
export default function Report(){
 // EG_REPORT_PAGINATION_V611
 const [collegeQuery,setCollegeQuery]=useState('')
 const [page,setPage]=useState(0)
 const [fitFilter,setFitFilter]=useState('all')
 const [sortMode,setSortMode]=useState('recommended')
const {id}=useParams(),[report,setReport]=useState(null),[tab,setTab]=useState('colleges'),[loading,setLoading]=useState(true),[savedIds,setSavedIds]=useState([]),[saving,setSaving]=useState(false),navigate=useNavigate()
 useEffect(()=>{api('/predictions/'+id).then(data=>{setReport(data);setSavedIds(data.result?.shortlist_programme_ids||[])}).catch(e=>{notify.error(e.message);navigate('/my-predictions')}).finally(()=>setLoading(false))},[id,navigate])
 const toggleSaved=async programmeId=>{
  if(!programmeId||saving)return
  const next=savedIds.includes(programmeId)?savedIds.filter(x=>x!==programmeId):[...savedIds,programmeId]
  if(next.length>20){notify.error('You can save up to 20 programmes per report');return}
  setSaving(true)
  try{const data=await api('/predictions/'+id+'/shortlist',{method:'PUT',body:{programme_ids:next}})
   setSavedIds(data.programme_ids);notify.success(next.includes(programmeId)?'Programme saved':'Removed from shortlist')
  }catch(e){notify.error(e.message)}finally{setSaving(false)}
 }
 const [downloading,setDownloading]=useState(false),[emailing,setEmailing]=useState(false)
 const download=async()=>{
  setDownloading(true)
  try{
   const r=await api('/reports/'+id+'/pdf',{raw:true});const blob=await r.blob();const url=URL.createObjectURL(blob)
   const name=(r.headers.get('content-disposition')||'').match(/filename="([^"]+)"/)?.[1]||'EduGuide-report-'+id.slice(0,8)+'.pdf'
   const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000)
   notify.success('Report downloaded')
  }catch(e){notify.error(e.message)}finally{setDownloading(false)}
 }
 const emailPdf=async()=>{
  setEmailing(true)
  try{const r=await api('/reports/'+id+'/email',{method:'POST'});notify.success('Report sent to '+r.email)}
  catch(e){notify.error(e.message)}finally{setEmailing(false)}
 }
 if(loading)return <><Header/><main className="shell report-page"><Skeleton/></main></>
 if(!report)return null
 const result=report.result||{},items=result.recommendations||[]

 // EG_REPORT_SEARCH_V611
 const normalizeSearch=value=>String(value||'')
  .normalize('NFKD')
  .toLowerCase()
  .replace(/[^a-z0-9]/g,'')

 const query=normalizeSearch(collegeQuery)

 const ignoredWords=new Set([
  'OF','AND','THE','FOR','AT','IN'
 ])

 const collegeAliases=value=>{
  const name=String(value||'')
  const segments=name.split(/[,;()]/)
  const variants=[name,...segments]

  const result=[name]

  for(const variant of variants){
   const words=variant.toUpperCase()
    .split(/[^A-Z0-9]+/)
    .filter(Boolean)

   for(const tokens of [
    words,
    words.filter(word=>!ignoredWords.has(word))
   ]){
    // Support abbreviated institution names followed
    // by city and campus information.
    for(let n=2;n<=tokens.length;n++){
     result.push(
      tokens.slice(0,n)
       .map(word=>word[0]).join('')
     )
    }
   }
  }
  return result
 }

 const filteredItems=items.filter(x=>{
  if(fitFilter!=='all'&&x.fit!==fitFilter)
   return false

  if(!query)return true

  return [
   ...collegeAliases(x.college),
   x.college_code,
   x.branch,
   x.canonical_branch_label,
   x.branch_code,
   x.city
  ].some(value=>
   normalizeSearch(value).includes(query)
  )
 })

 const sortedItems=[...filteredItems]

 const exactRank=x=>{
  const rank=Number(
   x.closing_rank_exact??x.closing_rank
  )
  return Number.isFinite(rank)?rank:null
 }

 if(sortMode==='name'){
  sortedItems.sort((a,b)=>
   String(a.college||'').localeCompare(
    String(b.college||'')
   )
  )
 }

 if(sortMode==='cutoff-low'||sortMode==='cutoff-high'){
  sortedItems.sort((a,b)=>{
   const first=exactRank(a)
   const second=exactRank(b)

   if(first===null)return second===null?0:1
   if(second===null)return -1

   return sortMode==='cutoff-low'
    ?first-second
    :second-first
  })
 }

 const pageSize=15

 const pageCount=Math.max(
  1,Math.ceil(sortedItems.length/pageSize)
 )

 const currentPage=Math.min(page,pageCount-1)
 const firstIndex=currentPage*pageSize

 const pageItems=sortedItems.slice(
  firstIndex,firstIndex+pageSize
 )

 return <><Header/><main className="shell report-page"><Link to="/my-predictions" className="back-link"><ArrowLeft size={16}/> All my predictions</Link><div className="report-title-bar"><div><div className="eyebrow"><CheckCircle2 size={14}/> YOUR REPORT IS READY</div><h1>Your next chapter starts here.</h1><p>{report.exam} · Rank {formatRank(report.rank)} · {report.category} · {result.selected_branch_label||result.selected_branch||report.location}</p></div><div className="report-title-actions"><Button variant="secondary" loading={emailing} onClick={emailPdf} icon={Mail}>Email me the PDF</Button><Button loading={downloading} onClick={download} icon={Download}>Download PDF</Button></div></div>
 <div className="report-disclaimer" role="note"><ShieldCheck size={19}/><p><strong>Historical guidance, not guaranteed admission.</strong> College and branch recommendations are indicative. Actual results depend on official eligibility, category rules, seat availability and counselling allotment. <Link to="/legal/disclaimer">Read full disclaimer.</Link></p></div>
 {result.is_demo&&!result.candidate_data&&<div className="demo-banner"><Info size={18}/><div><strong>Demo results use synthetic college and cutoff data.</strong><span> These are not actual KCET/COMEDK ranks. Admins must import verified official records before public use.</span></div></div>}

 {result.candidate_data&&<div className="demo-banner">
   <Info size={18}/>
   <div>
     <strong>{result.runtime_mode==='REAL_STAGING'
      ?'Real historical admission evidence'
      :'Development-only experimental report.'}</strong>
     <p>Historical candidate records are real-source data
     but are not production-approved. No real payment is permitted.</p>
     {result.historical_only
       ?<p>Historical category comparison only. Evidence through {result.reference_year}, Round {result.target_round}. No current-cycle forecast.</p>
       :<p>Forecast target: {result.target_year} Round {result.target_round}.
        Estimates are not official closing ranks.</p>}
   </div>
 </div>}
 <div className="report-metrics"><div><span>Programmes found</span><strong>{items.length}</strong><small>Matching exam and category</small></div><div><span>Safer historical fits</span><strong>{items.filter(x=>x.fit==='historically_within').length}</strong><small>Historical comparison only</small></div><div><span>Saved report</span><strong>Unlocked</strong><small>Reopen anytime without repaying</small></div></div>
 <div className="tabs" role="tablist"><button role="tab" aria-selected={tab==='colleges'} className={tab==='colleges'?'active':''} onClick={()=>setTab('colleges')}><GraduationCap size={17}/> College matches</button><button role="tab" aria-selected={tab==='shortlist'} className={tab==='shortlist'?'active':''} onClick={()=>setTab('shortlist')}><Bookmark size={17}/> Shortlist ({savedIds.length})</button><button role="tab" aria-selected={tab==='careers'} className={tab==='careers'?'active':''} onClick={()=>setTab('careers')}><Sparkles size={17}/> Career insights</button><button role="tab" aria-selected={tab==='about'} className={tab==='about'?'active':''} onClick={()=>setTab('about')}><Info size={17}/> How to read this</button></div>
 {tab==='colleges'&&<section className="report-grid"><div className="report-list"><div className="report-list-head"><h2>Colleges and branches</h2>
    <div style={{margin:'16px 0'}}>
     <label htmlFor="college-search">
      Search your college recommendations
     </label>
     <input
      id="college-search"
      className="input"
      type="search"
      value={collegeQuery}
      onChange={e=>{
        setCollegeQuery(e.target.value)
        setPage(0)
       }}
      placeholder="College name, BNMIT, E015..." 
      style={{width:'100%',marginTop:8}}
     />
     <p role="status">
             {sortedItems.length
        ?`Showing ${firstIndex+1}-${Math.min(firstIndex+pageSize,sortedItems.length)} of ${sortedItems.length} matching programmes`
        :'No matching programmes'}
       {' '}({items.length} stored in this report)
     </p>
     {collegeQuery&&
      <button type="button" className="btn btn-outline"
       onClick={()=>{
        setCollegeQuery('')
        setPage(0)
       }}>
       Clear search
      </button>}
     {sortedItems.length===0&&items.length>0&&
      <p>No matching college in this saved report.
       Check the selected branch, category and round.</p>}
          <div style={{
       display:'grid',
       gridTemplateColumns:'repeat(auto-fit,minmax(180px,1fr))',
       gap:12,
       marginTop:16
      }}>
       <label>
        Historical fit
        <select className="input"
         value={fitFilter}
         onChange={e=>{
          setFitFilter(e.target.value)
          setPage(0)
         }}>
         <option value="all">All historical fits</option>
         <option value="historically_within">Safer historical fit</option>
         <option value="near_historical_cutoff">Target historical fit</option>
         <option value="historically_above">Reach historical fit</option>
        </select>
       </label>
       <label>
        Sort by
        <select className="input"
         value={sortMode}
         onChange={e=>{
          setSortMode(e.target.value)
          setPage(0)
         }}>
         <option value="recommended">Recommended order</option>
         <option value="name">College name A-Z</option>
         <option value="cutoff-low">Closing rank: low to high</option>
         <option value="cutoff-high">Closing rank: high to low</option>
        </select>
       </label>
      </div>

      {result.candidate_data&&
       result.recommendations_complete!==true&&
       <small className="muted">
        This saved report may have been generated
        with an earlier recommendation limit.
        Search covers its original saved results.
       </small>}

     </div><p>{result.selected_branch
      ?'Matching your selected branch: '+result.selected_branch
      :'Sorted by historical cutoff fit and selected interests.'}</p></div>{!items.length?<div className="empty-state"><Search size={32}/><h3>No verified records yet</h3><p>{result.notice}</p></div>:<>{pageItems.map((x,i)=><div className="college-row" key={x.programme_id||x.college_code+'-'+x.branch_code}><div className="college-number">{firstIndex+i+1}</div><div className="college-data"><h3>{x.college}</h3>
     {x.college_code&&
      <small className="muted">
       College code: {x.college_code}
      </small>}<p>{x.canonical_branch_label||x.branch}
     {x.canonical_branch_label&&
      x.canonical_branch!==x.branch&&
      <small className="muted" style={{display:'block'}}>
       Source programme: {x.branch}
      </small>} · {x.branch_code}</p>
    <div className="college-explain">{x.interest_note}</div>

     {(x.history||[]).length>0&&
      <details style={{marginTop:12}}>
       <summary>
        Historical cutoffs ({x.history.length} observations)
       </summary>
       <div style={{overflowX:'auto'}}>
        <table style={{width:'100%',marginTop:10}}>
         <thead>
          <tr>
           <th scope="col">Year</th>
           <th scope="col">Round</th>
           <th scope="col">Closing rank</th>
          </tr>
         </thead>
         <tbody>
          {x.history.map((row,index)=>
           <tr key={`${row.year}-${row.round}-${index}`}>
            <td>{row.year}</td>
            <td>{row.round}</td>
            <td>{formatRank(row.closing_rank)}</td>
           </tr>
          )}
         </tbody>
        </table>
       </div>
      </details>}

    {result.candidate_data&&<div
      style={{marginTop:10,fontSize:13,lineHeight:1.6}}>

      <p><strong>Experimental cutoff estimate:</strong>{' '}
        {x.experimental_estimate==null
          ?(result.historical_only
            ?'Unavailable for historical category'
            :'Insufficient comparable history')
          :Number(x.experimental_estimate).toLocaleString('en-IN')}
        {x.experimental_estimate!=null&&
          ` (${x.forecast_target_year}, Round ${x.forecast_target_round})`}
      </p>

      {x.seat_evidence&&<p>
        <strong>Historical seat intake:</strong>{' '}
        {x.seat_evidence.total_seats} seats
        ({x.seat_evidence.year}; not current vacancies)
      </p>}

      <p>Placement figures and current vacancies: not verified.</p>

      {(x.career_evidence||[]).length>0&&
        <details>
          <summary>Related career evidence</summary>
          {(x.career_evidence||[]).map(e=>
            <div key={e.source_url} style={{marginTop:8}}>
              <a href={e.source_url} target="_blank"
                rel="noopener noreferrer">{e.title}</a>
              <p>{e.provider} - {e.source_date}</p>
            </div>
          )}
        </details>
      }

    </div>}</div><div className="college-result"><span className={'fit-badge '+FIT[x.fit].className}>{FIT[x.fit].label}</span><small>Closing rank · {x.year} {x.round}</small><strong>{formatRank(x.closing_rank_exact??x.closing_rank)}</strong>{x.source_url&&<a className="source-link" href={x.source_url} target="_blank" rel="noopener noreferrer">Official source</a>}<button type="button" className={'shortlist-save '+(savedIds.includes(x.programme_id)?'saved':'')} disabled={saving||!x.programme_id} aria-pressed={savedIds.includes(x.programme_id)} onClick={()=>toggleSaved(x.programme_id)}><Bookmark size={15} fill={savedIds.includes(x.programme_id)?'currentColor':'none'}/>{savedIds.includes(x.programme_id)?'Saved':'Save'}</button></div></div>)}{pageCount>1&&
      <nav aria-label="Recommendation pages"
       style={{
        display:'flex',
        alignItems:'center',
        justifyContent:'space-between',
        flexWrap:'wrap',
        gap:12,
        marginTop:24
       }}>
       <button type="button"
        className="btn btn-outline"
        disabled={currentPage===0}
        onClick={()=>setPage(currentPage-1)}>
        <ArrowLeft size={16}/> Previous
       </button>
       <span aria-live="polite">
        Page {currentPage+1} of {pageCount}
       </span>
       <button type="button"
        className="btn btn-outline"
        disabled={currentPage+1>=pageCount}
        onClick={()=>setPage(currentPage+1)}>
        Next <ArrowRight size={16}/>
       </button>
      </nav>}</>}</div><aside className="report-side"><div className="side-module"><div className="side-module-icon"><Lightbulb size={20}/></div><h3>Why these branches?</h3><p>{report.interests.length?'We cross-reference your interests in '+report.interests.join(', ')+' against curated branch mappings.':'You haven’t selected interests, so admission fit takes priority.'}</p></div><div className="side-module neutral"><ShieldCheck size={22}/><h3>Read with confidence</h3><p>Historical fit is not an admission probability. Seat intake, counselling phase and eligibility can change results.</p></div></aside></section>}
 {tab==='shortlist'&&<ShortlistCompare reportId={id} items={items} savedIds={savedIds} saving={saving} onToggle={toggleSaved} onBrowse={()=>setTab('colleges')}/>}
 
 {tab==='careers'&&(result.candidate_data
   ?<section className="method-card">
     <h2>Your saved career evidence</h2>
     <p>Source-linked information captured when this
     report was generated. It is not a career-growth forecast.</p>
     {Array.from(new Map(
       items.flatMap(x=>x.career_evidence||[])
       .map(x=>[x.source_url,x])
     ).values()).map(e=>
       <article key={e.source_url}
         style={{padding:'12px 0',borderBottom:'1px solid #ddd'}}>
         <h3><a href={e.source_url} target="_blank"
           rel="noopener noreferrer">{e.title}</a></h3>
         <p>{e.provider} - {e.source_date}</p>
         <small>{e.domains.join(', ')}</small>
       </article>
     )}
     {!items.some(x=>x.career_evidence?.length)&&
       <p>No fresh matching career evidence was available
       when this report was generated.</p>}
   </section>
   :<CareerInsights report={report}/>)}

 {tab==='about'&&<div className="method-card"><h2>What your results mean</h2><p>{result.methodology}</p><div className="method-item"><span className="fit-badge fit-good">Safer historical fit</span><p>Your rank was at or better than a relevant previously published closing rank. Not a guaranteed seat.</p></div><div className="method-item"><span className="fit-badge fit-mid">Target historical fit</span><p>Your rank is within 15% above the available historical closing rank. It is a heuristic, not a probability.</p></div><div className="method-item"><span className="fit-badge fit-low">Reach historical fit</span><p>Your rank was above that historical closing rank; availability may still change.</p></div><div className="info-inline"><Info size={17}/>{result.notice}</div></div>}
 </main></>
}
function CareerInsights({report}){const [trends,setTrends]=useState([])
 useEffect(()=>{api('/career/trends').then(setTrends).catch(()=>{})},[])
 return <div className="career-layout"><div><div className="report-list-head"><h2>Where your interests can take you</h2><p>Explore technology pathways. We do not predict future salaries or guaranteed jobs.</p></div>{trends.map(t=><div className="trend-card" key={t.id}><div className="trend-icon"><BookOpen size={20}/></div><div><h3>{t.technology}</h3><p>{t.summary}</p><div className="trend-tags">{(t.branches||[]).map(x=><span key={x}>{x}</span>)}</div>{t.is_demo&&<small className="demo-text">Illustrative topic only · no verified market evidence</small>}{!t.is_demo&&<a target="_blank" rel="noreferrer" href={t.source_url} className="source-link">Source details <ArrowRight size={13}/></a>}</div></div>)}</div><aside className="side-module"><Sparkles size={22}/><h3>Technology is only one part of the choice.</h3><p>Course content, skill flexibility and your interests matter more than a single trending headline.</p></aside></div>
}

export function MyPredictions(){const {user,loading}=useAuth(),[items,setItems]=useState([]),[busy,setBusy]=useState(true),navigate=useNavigate()
 useEffect(()=>{if(loading)return;if(!user){setBusy(false);return}api('/predictions').then(setItems).catch(e=>notify.error(e.message)).finally(()=>setBusy(false))},[user,loading])

 const [retrying,setRetrying]=useState(null)

 const retryReport=async(id)=>{
   if(retrying)return
   setRetrying(id)

   try{
     const result=await api(
       '/payments/retry-report/'+encodeURIComponent(id),
       {method:'POST',body:{}}
     )

     if(result.report_status==='paid'){
       notify.success('Your report is ready')
       navigate('/report/'+id)
     }else{
       notify.success('Payment saved. Report is still pending.')
       const refreshed=await api('/predictions')
       setItems(refreshed)
     }
   }catch(e){
     notify.error(e.message)
   }finally{
     setRetrying(null)
   }
 }

 return <><Header/><main className="shell history-page"><div className="section-heading left"><span className="eyebrow"><FileClock size={13}/> YOUR LIBRARY</span><h1>My predictions</h1><p>Every purchased report, always within reach.</p></div>
    {!user&&!loading?<div className="empty-state"><FileText size={32}/><h2>Not signed in yet</h2><p>Your reports will appear here after you make your first prediction.</p><Link className="btn btn-primary" to="/predict">Get started <ArrowRight size={17}/></Link></div>:busy?<Skeleton/>:!items.length?<div className="empty-state"><FileText size={32}/><h2>No reports just yet</h2><p>Find your colleges and you'll see your purchased reports here.</p><Link className="btn btn-primary" to="/predict">Predict my colleges <ArrowRight size={17}/></Link></div>:<div className="history-list">{items.map(x=><div className="history-row" key={x.id}><div className="history-avatar"><FileText size={20}/></div><div><h3>{x.exam} · Rank {formatRank(x.rank)}</h3><p>{formatDate(x.date)} · {x.category}</p></div><span className={'status-chip '+(x.status==='paid'?'paid':'pending')}>{x.status==='paid'?'Purchased':x.status==='paid_pending_report'?'Paid - report pending':'Awaiting payment'}</span>{x.status==='paid'?<Link className="btn btn-outline btn-sm" to={'/report/'+x.id}>View report <ArrowRight size={15}/></Link>:x.status==='paid_pending_report'?<Button loading={retrying===x.id} disabled={!!retrying} onClick={()=>retryReport(x.id)}>Retry report - no charge</Button>:<Link className="btn btn-outline btn-sm" to={'/checkout/'+x.id}>Complete payment <ArrowRight size={15}/></Link>}</div>)}</div>}</main></>
}
