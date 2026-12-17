import React,{useEffect,useState} from 'react'
import {Link,useParams} from 'react-router-dom'
import {ShieldAlert} from 'lucide-react'
import {Header,Footer,Loader} from '../components/UI'
import {api} from '../lib/api'
import './legal.css'

const labels={terms:'Terms of Service',privacy:'Privacy Policy',disclaimer:'Admission Disclaimer'}
const others={terms:['privacy','disclaimer'],privacy:['terms','disclaimer'],disclaimer:['terms','privacy']}

/** Plain policy text → headings ("## "), bullet lists ("- ") and paragraphs. */
function Policy({text}){
  const blocks=[];let list=null
  String(text||'').split('\n').map(l=>l.trim()).filter(Boolean).forEach((line,i)=>{
    if(line.startsWith('- ')){(list||(list=[])).push(line.slice(2));return}
    if(list){blocks.push(<ul key={'u'+i}>{list.map(x=><li key={x}>{x}</li>)}</ul>);list=null}
    blocks.push(line.startsWith('## ')?<h2 key={i}>{line.slice(3)}</h2>:<p key={i}>{line}</p>)
  })
  if(list)blocks.push(<ul key="last">{list.map(x=><li key={x}>{x}</li>)}</ul>)
  return <div className="lg-text">{blocks}</div>
}

export default function LegalPage(){
  const {kind}=useParams(),[data,setData]=useState(null),[error,setError]=useState('')
  useEffect(()=>{setError('');setData(null);window.scrollTo(0,0);api('/legal/documents').then(setData).catch(e=>setError(e.message))},[kind])
  if(!labels[kind])return <><Header/><main className="lg" id="main"><h1>Page not found</h1><Link to="/">Return home</Link></main><Footer/></>
  const doc=data?.documents?.[kind]
  const content=kind==='disclaimer'?data?.disclaimer:doc?.content
  return <><Header/><main className="lg" id="main">
    <p className="lg-eyebrow">Legal</p>
    <h1>{doc?.title||labels[kind]}</h1>
    {doc?.status==='published'&&<p className="lg-meta">Version {doc.version}</p>}
    <div className="lg-key"><b>In short:</b> Namma College gives estimates from past closing ranks. They are not a guarantee of any college, branch or seat, and only KEA or COMEDK allot seats. Always check official sources before you decide.</div>
    {!data&&!error?<Loader label="Loading…"/>:error?<p className="inline-error" role="alert">{error}</p>:<>
      {doc&&doc.status!=='published'&&<div className="legal-draft-banner"><ShieldAlert size={18}/> Draft, not yet published.</div>}
      <Policy text={content}/>
    </>}
    <nav className="lg-more" aria-label="Other policies">{others[kind].map(k=><Link key={k} to={'/legal/'+k}>{labels[k]}</Link>)}</nav>
  </main><Footer/></>
}
