
import React,{useState} from 'react'
import {api} from '../lib/api'

function label(value){
 return String(value||'').replaceAll('_',' ')
}

export default function PdfIdentityReview({item}){

 const [report,setReport]=useState(
  item.identity_validation||null
 )
 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')

 async function inspect(){
  setBusy(true)
  setError('')
  try{
   setReport(await api(
    '/admin/data/pdf-imports/'+
    encodeURIComponent(item.id)+
    '/identity-validation'
   ))
  }catch(err){
   setError(err.message)
  }finally{
   setBusy(false)
  }
 }

 return <section className="admin-panel"
  style={{padding:16,margin:'16px 0'}}>

  <h3>Automatic identity validation</h3>

  {!report&&<button type="button"
   className="btn btn-outline btn-sm"
   disabled={busy}
   onClick={inspect}>
   {busy?'Checking historical evidence...':'Inspect programme identities'}
  </button>}

  {error&&<p role="alert">{error}</p>}

  {report&&<>

   <strong>{label(report.status)}</strong>

   <div className="stats-grid" style={{margin:'16px 0'}}>
    {[
     ['Records checked',report.records_examined],
     ['Programmes',report.programme_count],
     ['Identity exceptions',report.identity_exception_programmes],
     ['Same-scope rank comparisons',
      report.same_scope_rank_comparisons]
    ].map(([name,value])=>
     <div key={name} className="stat-card">
      <span>{name}</span>
      <strong>{Number(value||0).toLocaleString('en-IN')}</strong>
     </div>
    )}
   </div>

   <p>Source: {label(report.source_status)}</p>

   <h4>Identity classification</h4>

   {Object.entries(report.programme_status_counts||{}).map(
    ([status,count])=>
     <p key={status}>{label(status)}: {count}</p>
   )}

   {!!Object.keys(report.validation_errors||{}).length&&<>
    <h4>Validation exceptions</h4>
    {Object.entries(report.validation_errors).map(
     ([reason,count])=>
      <p key={reason}>{label(reason)}: {count}</p>
    )}
   </>}

   {!!report.identity_review_examples?.length&&
    <details>
     <summary>Programme review examples</summary>
     <div className="table-wrap">
      <table className="data-table">
       <thead><tr>
        <th>College</th>
        <th>Branch</th>
        <th>Review reason</th>
       </tr></thead>
       <tbody>
        {report.identity_review_examples.map((row,i)=>
         <tr key={i}>
          <td>{row.college_code} — {row.college}</td>
          <td>{row.branch}</td>
          <td>{label(row.status)}</td>
         </tr>
        )}
       </tbody>
      </table>
     </div>
    </details>}

   {!!report.validation_examples?.length&&
    <details>
     <summary>Validation error examples</summary>
     {report.validation_examples.map((row,i)=>
      <p key={i}>
       {label(row.reason)} — {row.college_code||'Document'}
       {row.branch?` / ${row.branch}`:''}
       {row.source_page?` / Page ${row.source_page}`:''}
      </p>
     )}
    </details>}

   {report.examples_truncated&&<p className="muted">
    Examples are limited. The counts include all detected cases.
   </p>}

   <p className="muted">
    Identity candidates are not approved equivalences.
    Source authorization is pending. Student predictions
    have not been updated by this check.
   </p>

  </>}

 </section>
}
