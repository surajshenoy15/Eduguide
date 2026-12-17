import PdfReleaseReview from '../components/PdfReleaseReview'
import PdfIdentityReview from '../components/PdfIdentityReview'

import React,{useEffect,useState} from 'react'
import {api} from '../lib/api'
import {Button,Field,notify} from '../components/UI'

export default function AdminDataIntegrity(){

 const [items,setItems]=useState([])
 const [file,setFile]=useState(null)
 const [exam,setExam]=useState('KCET')
 const [year,setYear]=useState(new Date().getFullYear())
 const [round,setRound]=useState('1')
 const [quota,setQuota]=useState('GENERAL')
 const [busy,setBusy]=useState(false)
 const [result,setResult]=useState(null)
 const [error,setError]=useState('')
 const [fileKey,setFileKey]=useState(0)
 const [jobs,setJobs]=useState([])
 const [model,setModel]=useState(null)
 const [acting,setActing]=useState('')
 const loadModel=()=>api('/admin/data/forecast-model',{silent:true}).then(setModel).catch(()=>{})
 useEffect(()=>{loadModel()},[])
 useEffect(()=>{if(!model?.models?.some(m=>m.updating))return;const t=setInterval(loadModel,8000);return()=>clearInterval(t)},[model])
 const toggleUse=async item=>{
   setActing(item.id)
   try{
     const r=await api(`/admin/data/pdf-imports/${item.id}/${item.in_predictions?'stop-using':'use-in-predictions'}`,{method:'POST',body:{}})
     notify.success(item.in_predictions?(r.restored_previous?'Stopped. The earlier list is back in use.':'Stopped using this list.'):`${Number(r.records).toLocaleString('en-IN')} cutoffs added to predictions. The model is updating.`)
     await load(); loadModel()
   }catch(e){notify.error(e.message)}finally{setActing('')}
 }

 const load=async()=>{
   try{
     const [list,running]=await Promise.all([api('/admin/data/pdf-imports',{silent:true}),api('/admin/data/pdf-imports/jobs',{silent:true})])
     setItems(list); setJobs(running)
   }catch(e){
     setError(e.message)
   }
 }

 useEffect(()=>{load()},[])
 // While a PDF is being read (a minute or two), check every few seconds.
 const reading=jobs.some(j=>j.status==='processing')
 useEffect(()=>{
   if(!reading)return
   const t=setInterval(async()=>{
     try{
       const next=await api('/admin/data/pdf-imports/jobs',{silent:true})
       const done=jobs.filter(j=>j.status==='processing'&&!next.some(n=>n.id===j.id&&n.status==='processing'))
       for(const j of done){const failed=next.find(n=>n.id===j.id&&n.status==='failed'); failed?notify.error(j.filename+': '+(failed.errors[0]||'could not be read')):notify.success(j.filename+' is ready')}
       if(done.length)await load(); else setJobs(next)
     }catch{}
   },4000)
   return()=>clearInterval(t)
 },[reading,jobs])

 const upload=async e=>{
   e.preventDefault()

   if(!file)return

   if(file.size>32*1024*1024){
     setError('Maximum PDF size is 32 MB.')
     return
   }

   const body=new FormData()

   body.append('file',file)
   body.append('exam',exam)
   body.append('year',String(year))
   body.append('round_no',round)
   body.append('quota',quota)

   setBusy(true)
   setError('')
   setResult(null)

   try{

     const response=await api('/admin/data/pdf-imports',{
       method:'POST',body
     })

     setFile(null)
     setFileKey(x=>x+1)

     notify.success(response.filename+' uploaded. Reading it takes a minute or two.')

     await load()

   }catch(e){

     setError(e.message)

   }finally{

     setBusy(false)

   }
 }

 return <div className="admin-panel" style={{padding:24}}>
   <h2>Upload cutoff PDFs</h2>

   <p className="muted">
     Upload official KEA or COMEDK cutoff documents.
     Namma College extracts and validates admission records automatically.
   </p>

   <form onSubmit={upload}
     style={{display:'grid',gap:16,margin:'24px 0'}}>

     <div className="form-grid">

       <Field label="Entrance examination">
         <select className="input select" value={exam}
           disabled={busy}
           onChange={e=>{
             setExam(e.target.value)
             setQuota('GENERAL')
             setRound('1')
           }}>
           <option value="KCET">KCET / KEA</option>
           <option value="COMEDK">COMEDK</option>
         </select>
       </Field>

       <Field label="Admission year">
         <input className="input" type="number" required
           min="2022" max={new Date().getFullYear()+2}
           value={year} disabled={busy}
           onChange={e=>setYear(e.target.value)}/>
       </Field>

       <Field label="Counselling round">
         <select className="input select" value={round}
           disabled={busy}
           onChange={e=>setRound(e.target.value)}>
           {[1,2,3,...(exam==='COMEDK'?[4]:[])].map(n=>
             <option key={n} value={n}>Round {n}</option>
           )}
         </select>
       </Field>

       <Field label="Quota">
         <select className="input select" value={quota}
           disabled={busy}
           onChange={e=>setQuota(e.target.value)}>
           <option value="GENERAL">General / Rest of Karnataka</option>
           {exam==='KCET'&&
             <option value="HK">Kalyana Karnataka</option>
           }
         </select>
       </Field>

     </div>

     <Field label="Official cutoff document (PDF, up to 32 MB)">
       <input key={fileKey} required
         className="input" type="file"
         accept=".pdf,application/pdf" disabled={busy}
         onChange={e=>setFile(e.target.files?.[0]||null)}/>
     </Field>

     <Button type="submit" loading={busy} disabled={busy}>
       Extract and verify cutoff data
     </Button>

     {busy&&<p role="status">
       Processing the document. Large PDFs may take several minutes.
       Keep this page open.
     </p>}

   </form>

   {error&&<div role="alert" className="validation-errors">
     {error}
   </div>}

   {result&&<section className="admin-panel"
     style={{padding:18,marginBottom:20}}>

     <h3>Extraction results</h3>

     <p>{result.filename}</p>

     <div className="stats-grid">
       {[
         ['Extracted records',result.records],
         ['Colleges',result.colleges],
         ['Pages processed',result.pages],
         ['Duplicate keys',result.duplicate_keys]
       ].map(([label,value])=>
         <div className="stat-card" key={label}>
           <span>{label}</span>
           <strong>{value}</strong>
         </div>
       )}
     </div>

     <p>Technical validation: {result.technical_validation}</p>

     <p>Numeric reconciliation:
       {' '}{result.numeric_reconciliation.status}
     </p>

     <p>Independent rank verification:
       {' '}{result.independent_cell_verification?.status || 'Not run'}
     </p>

     <p>Physical rank cells checked:
       {' '}{Number(result.independent_cell_verification?.checked_rank_cells || 0).toLocaleString('en-IN')}
     </p>

     <p>Document stage: {result.document_stage}</p>

     <PdfIdentityReview key={result.id} item={result}/>
     <PdfReleaseReview key={'release-'+result.id} item={result}/>

     {!!result.issues?.length&&<>
       <h4>Outstanding issues</h4>
       {result.issues.map((issue,i)=>
         <p key={i}>{issue.replaceAll('_',' ')}</p>
       )}
     </>}

     <p className="muted">
       Data stored successfully. Source authorization and
       prediction refresh are not enabled yet.
     </p>

     <div className="table-wrap">
       <table className="data-table">
         <thead><tr>
           <th>College</th>
           <th>Branch</th>
           <th>Category</th>
           <th>Closing rank</th>
         </tr></thead>

         <tbody>{result.preview?.map((row,i)=>
           <tr key={i}>
             <td>{row.college}</td>
             <td>{row.branch}</td>
             <td>{row.category}</td>
             <td>{row.closing_rank}</td>
           </tr>
         )}</tbody>
       </table>
     </div>

   </section>}

   {jobs.length>0&&<><h3>Being read</h3>
   {jobs.map(j=><section className="admin-panel" key={j.id} style={{padding:16,margin:'12px 0'}}>
     <strong>{j.filename}</strong>
     <p role="status">{j.status==='processing'?'Reading the PDF and checking every rank. This takes a minute or two; you can leave this page.':'Could not be read: '+(j.errors[0]||'unknown problem')}</p>
   </section>)}</>}

   {model&&<section className="ds-model" aria-labelledby="ds-model-h">
     <div className="ds-model-head"><h3 id="ds-model-h">Prediction model</h3>
       <Button variant="secondary" size="sm" onClick={async()=>{await api('/admin/data/forecast-model/retrain',{method:'POST',body:{}});notify.success('Updating the model. This takes a minute or two.');loadModel()}}>Update now</Button></div>
     <p className="muted">It updates itself whenever cutoffs are added. Each score is how far off it was, typically, when it predicted a past season it had not seen. "Before the round" uses earlier years only; "after the previous round" also uses that season's earlier round.</p>
     <div className="ds-model-grid">{model.models.map(m=><div key={m.exam+m.quota}>
       <b>{m.exam}{m.exam==='KCET'?(m.quota==='HK'?' · Kalyana Karnataka':' · General'):''}</b>
       <small>{m.updating?'Updating…':m.years.length?`Learnt from ${m.years[0]}–${m.years[m.years.length-1]}, checked on ${m.checked_on.join(', ')}`:'Not trained yet'}</small>
       <table><tbody>{m.scores.map(s=><tr key={s.mode+s.round}><td>Round {s.round}</td><td>{s.mode==='in'?'after the previous round':'before the round'}</td><td>±{s.typical_error_percent}%</td></tr>)}</tbody></table>
     </div>)}</div>
   </section>}

   <h3>Previously uploaded PDFs</h3>

   {!items.length&&<p className="muted">
     No PDFs uploaded through the new workflow yet.
     Existing historical records remain preserved.
   </p>}

   {items.map(item=>
     <section className="admin-panel" key={item.id}
       style={{padding:16,margin:'12px 0'}}>

       <strong>{item.filename}</strong>

       <p>{item.exam} · {item.year} · Round {item.round_no}
         {' '}· {item.quota}</p>

       <p>{Number(item.records).toLocaleString('en-IN')} records
         {' '}· {item.technical_validation}</p>

       <div className="ds-use">
         {item.in_predictions
           ?<><span className="ac-pill ac-pill-ok">Used in predictions</span><Button variant="secondary" size="sm" loading={acting===item.id} onClick={()=>toggleUse(item)}>Stop using</Button></>
           :items.some(o=>o.id!==item.id&&o.in_predictions&&o.exam===item.exam&&o.year===item.year&&o.round_no===item.round_no&&o.quota===item.quota)
           ?<><span className="ac-pill">Same round as a list in use</span><Button variant="secondary" size="sm" loading={acting===item.id} onClick={()=>toggleUse(item)} title="Only one list per exam, year, round and quota is used. This swaps it in.">Use this one instead</Button></>
           :<><span className="ac-pill ac-pill-warn">Not used in predictions</span><Button size="sm" loading={acting===item.id} onClick={()=>toggleUse(item)}>Use in predictions</Button></>}
       </div>

       <details>
         <summary>Validation details</summary>

         <PdfIdentityReview item={item}/>
         <PdfReleaseReview item={item}/>

         <p style={{overflowWrap:'anywhere'}}>
           PDF checksum: {item.pdf_sha256}
         </p>

         <p>Numeric reconciliation:
           {' '}{item.numeric_reconciliation?.status}</p>

         <p>Independent rank verification:
           {' '}{item.independent_cell_verification?.status || 'Not run'}
         </p>

         {item.issues?.map((x,i)=><p key={i}>{x}</p>)}
       </details>

     </section>
   )}

 </div>
}
