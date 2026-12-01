
import React,{useState} from 'react'
import {ShieldCheck,History,LockKeyhole} from 'lucide-react'
import {api} from '../lib/api'

function readable(value){
 return String(value||'').replaceAll('_',' ')
}

export default function PdfReleaseReview({item}){

 const [data,setData]=useState(null)
 const [notes,setNotes]=useState('')
 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')
 const [message,setMessage]=useState('')

 const path='/admin/data/pdf-imports/'+
  encodeURIComponent(item.id)+'/release-review'

 async function inspect(){
  setBusy(true)
  setError('')
  try{
   setData(await api(path))
  }catch(err){
   setError(err.message)
  }finally{
   setBusy(false)
  }
 }

 async function verifyOfficial(){

  if(!data)return

  setBusy(true)
  setError('')
  setMessage('')

  try{

   const result=await api(
    '/admin/data/pdf-imports/'+
    encodeURIComponent(item.id)+
    '/official-source-check',{
     method:'POST',
     body:{
      version_fingerprint:data.version_fingerprint
     }
    }
   )

   setMessage('Official source check: '+readable(result.status))
   setData(await api(path))

  }catch(err){
   setError(err.message)
  }finally{
   setBusy(false)
  }
 }

 async function review(decision){

  if(!data||notes.trim().length<20)return

  setBusy(true)
  setError('')
  setMessage('')

  try{

   await api(path,{
    method:'POST',
    body:{
     decision,
     notes:notes.trim(),
     version_fingerprint:data.version_fingerprint
    }
   })

   setNotes('')
   setMessage(
    'Review decision saved. Publication remains disabled.'
   )

   setData(await api(path))

  }catch(err){
   setError(err.message)
  }finally{
   setBusy(false)
  }
 }

 return <section className="admin-panel"
  style={{padding:18,margin:'16px 0'}}>

  <h3><ShieldCheck size={20}/> Release governance</h3>

  <p className="muted">
   Inspect the exact source version and outstanding
   validation requirements before release.
  </p>

  <button type="button"
   className="btn btn-outline btn-sm"
   disabled={busy} onClick={inspect}>
   {busy?'Processing...':
    data?'Refresh evidence version':'Inspect release readiness'}
  </button>

  {error&&<p role="alert">{error}</p>}
  {message&&<p role="status">{message}</p>}

  {data&&<>

   <div className="stats-grid" style={{margin:'16px 0'}}>
    {[
     ['Records',data.records],
     ['Identity exceptions',
      data.identity_exception_programmes],
     ['Release blockers',data.blockers.length]
    ].map(([label,value])=>
     <div className="stat-card" key={label}>
      <span>{label}</span>
      <strong>{value}</strong>
     </div>
    )}
   </div>

   <p><LockKeyhole size={15}/> Publication not authorized</p>

   <h4>Official document verification</h4>

   {data.can_record_review&&
    <button type="button"
     className="btn btn-outline btn-sm"
     disabled={busy}
     onClick={verifyOfficial}>
     {busy?'Processing...':'Verify original official PDF'}
    </button>}

   {data.official_verification?<>
    <p>
     Result: {readable(data.official_verification.status)}
    </p>
    <p>
     Checked: {data.official_verification.checked_at}
    </p>

    {data.official_verification.official_url&&
     <p>
      <a href={data.official_verification.official_url}
       target="_blank" rel="noopener noreferrer">
       View recorded official source
      </a>
     </p>}

    <small style={{overflowWrap:'anywhere'}}>
     {data.official_verification.observed_sha256||
      'Remote checksum not available'}
    </small>
   </>:<p>No verification recorded for this evidence version.</p>}

   <p className="muted">
    A matching PDF checksum verifies document bytes only.
    It does not authorize publication.
   </p>

   <h4>Outstanding requirements</h4>

   {data.blockers.map(reason=>
    <p key={reason}>{readable(reason)}</p>
   )}

   <details>
    <summary>Evidence version fingerprints</summary>
    {[
     ['Document',data.document_sha256],
     ['Extracted records',data.rows_sha256],
     ['Historical registry',data.registry_sha256],
     ['Review version',data.version_fingerprint]
    ].map(([label,value])=>
     <div key={label} style={{margin:'12px 0'}}>
      <strong>{label}</strong>
      <p style={{overflowWrap:'anywhere'}}>{value}</p>
     </div>
    )}
   </details>

   <details>
    <summary>
     <History size={16}/> Same-scope source versions
    </summary>
    {data.source_versions.map(row=>
     <div key={row.id} style={{margin:'12px 0'}}>
      <strong>{readable(row.status)}</strong>
      <p>{row.created_at}</p>
      <small style={{overflowWrap:'anywhere'}}>
       {row.document_sha256}
      </small>
     </div>
    )}
   </details>

   {!!data.identity_review_examples?.length&&
    <details>
     <summary>Programme exceptions</summary>
     {data.identity_review_examples.map((row,index)=>
      <div key={index} style={{margin:'12px 0'}}>
       <strong>{row.college_code} — {row.branch}</strong>
       <p>{readable(row.status)}</p>
      </div>
     )}
    </details>}

   {data.can_record_review&&<>

    <label style={{display:'grid',gap:8,margin:'16px 0'}}>
     Review notes
     <textarea className="input"
      rows={4}
      maxLength={2000}
      value={notes}
      placeholder="Record verified findings or outstanding requirements..."
      onChange={e=>setNotes(e.target.value)}/>
    </label>

    <div style={{
     display:'flex',
     flexWrap:'wrap',
     gap:12
    }}>

     <button type="button"
      className="btn btn-outline btn-sm"
      disabled={busy||notes.trim().length<20}
      onClick={()=>review('HOLD')}>
      Record hold
     </button>

     <button type="button"
      className="btn btn-primary btn-sm"
      disabled={busy||notes.trim().length<20}
      onClick={()=>review('REQUEST_RELEASE_REVIEW')}>
      Request release review
     </button>

    </div>

   </>}

   <h4 style={{marginTop:24}}>Review history</h4>

   {!data.review_history.length&&
    <p>No review decisions recorded.</p>}

   {data.review_history.map(event=>
    <article className="admin-panel"
     key={event.id}
     style={{padding:12,margin:'8px 0'}}>
     <strong>{readable(event.decision)}</strong>
     <p>{event.notes}</p>
     <small>
      {event.created_at} — {
       event.matches_current_version
        ?'Current evidence version'
        :'Previous evidence version'
      }
     </small>
    </article>
   )}

   <p className="muted">
    Review decisions do not authorize publication or
    activate student predictions.
   </p>

  </>}

 </section>
}
