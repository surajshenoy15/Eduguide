import React,{useEffect,useState} from 'react'
import {Link,useParams} from 'react-router-dom'
import {FileText,ShieldAlert} from 'lucide-react'
import {Header,Footer,Loader} from '../components/UI'
import {api} from '../lib/api'
const labels={terms:'Terms of Service',privacy:'Privacy Notice',disclaimer:'Admission Disclaimer'}
export default function LegalPage(){
 const {kind}=useParams(),[data,setData]=useState(null),[error,setError]=useState('')
 useEffect(()=>{setError('');setData(null);api('/legal/documents').then(setData).catch(e=>setError(e.message))},[kind])
 if(!labels[kind])return <><Header/><main className="shell legal-page"><h1>Page not found</h1><Link to="/">Return home</Link></main></>
 const doc=data?.documents?.[kind]
 const title=doc?.title||labels[kind]
 const content=kind==='disclaimer'?data?.disclaimer:doc?.content
 return <><Header/><main className="shell legal-page"><span className="eyebrow"><FileText size={15}/> IMPORTANT INFORMATION</span><h1>{title}</h1>{!data&&!error?<Loader label="Loading policy…"/>:error?<p className="inline-error" role="alert">{error}</p>:<>
 {doc?.status==='draft'&&<div className="legal-draft-banner"><ShieldAlert size={18}/> Development draft only — awaiting legal review. Not approved for production publication.</div>}
 <p className="legal-document-text">{content}</p>
 {doc&&<p className="muted">Version: {doc.version} · Status: {doc.status}</p>}
 <p>Official admission decisions are made only by the relevant counselling authority. Review <Link to="/guide">how the application works</Link> before proceeding.</p>
 </>}</main><Footer/></>
}
