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

 const load=async()=>{
   try{
     setItems(await api('/admin/data/pdf-imports'))
   }catch(e){
     setError(e.message)
   }
 }

 useEffect(()=>{load()},[])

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

     setResult(response)
     setFile(null)
     setFileKey(x=>x+1)

     notify.success('PDF processed and staged')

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
     EduGuide extracts and validates admission records automatically.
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

       <p>{item.status==='pdf_candidate'
         ?'Extraction passed — source authorization pending'
         :'Staged with unresolved issues'}</p>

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
