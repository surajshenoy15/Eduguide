import React,{useEffect,useState} from 'react'
import {Link} from 'react-router-dom'
import {ArrowRight,Plus,ShieldCheck} from 'lucide-react'
import {Header,Footer} from '../components/UI'
import {api} from '../lib/api'
import './guide.css'

function Faq({item,open,onToggle,id}){
  return <div className={'gd-q'+(open?' open':'')}>
    <h3><button type="button" aria-expanded={open} aria-controls={id} onClick={onToggle}>
      <span>{item.question}</span><Plus size={20} aria-hidden="true"/></button></h3>
    <div className="gd-a" id={id} role="region"><div><p>{item.answer}</p></div></div>
  </div>
}

export default function Guide(){
  const [steps,setSteps]=useState(null),[faqs,setFaqs]=useState(null),[open,setOpen]=useState(0)
  useEffect(()=>{
    api('/guide',{silent:true}).then(g=>setSteps(g.steps)).catch(()=>setSteps([]))
    api('/guide/faqs',{silent:true}).then(f=>setFaqs(f.faqs||[])).catch(()=>setFaqs([]))
  },[])
  return <><Header/><main className="gd" id="main">
    <header className="gd-hero">
      <p className="gd-eyebrow">How it works</p>
      <h1>From your rank to a college list<br/><span>in about a minute.</span></h1>
      <p>No sign-in needed to start. You only pay when you want the full report.</p>
      <Link to="/predict" className="gd-cta">Find my colleges<ArrowRight size={18} aria-hidden="true"/></Link>
    </header>

    <section className="gd-steps" aria-labelledby="gd-steps-h">
      <h2 id="gd-steps-h" className="gd-sr">Steps</h2>
      {!steps?<ol className="gd-list">{[0,1,2].map(i=><li key={i} className="gd-skel"/>)}</ol>:
      <ol className="gd-list">{steps.map((s,i)=><li key={s.number} style={{'--i':i}}>
        <span className="gd-num">{s.number}</span>
        <div><h3>{s.title}</h3><p>{s.description}</p></div>
      </li>)}</ol>}
    </section>

    <section className="gd-faq" aria-labelledby="gd-faq-h">
      <div className="gd-faq-side">
        <h2 id="gd-faq-h">Questions students ask</h2>
        <p>Can't find your answer? Use the chat button at the bottom right of any page.</p>
        <div className="gd-note"><ShieldCheck size={18} aria-hidden="true"/><span>Namma College is independent of KEA and COMEDK. Predictions are estimates, not a guaranteed seat. <Link to="/legal/disclaimer">Read the disclaimer</Link></span></div>
      </div>
      <div className="gd-faq-list">
        {!faqs?[0,1,2,3].map(i=><div key={i} className="gd-skel"/>):
          faqs.map((f,i)=><Faq key={f.question} item={f} id={'gd-a'+i} open={open===i} onToggle={()=>setOpen(open===i?-1:i)}/>)}
      </div>
    </section>
  </main><Footer/></>
}
