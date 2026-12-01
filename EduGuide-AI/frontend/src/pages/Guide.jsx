import React,{useEffect,useState} from 'react'
import {Link} from 'react-router-dom'
import {ArrowRight,BookOpen,GraduationCap,ShieldCheck} from 'lucide-react'
import {Header,Footer,Loader,notify} from '../components/UI'
import {api} from '../lib/api'

export default function Guide(){
 const [guide,setGuide]=useState(null),[faqs,setFaqs]=useState([]),[loading,setLoading]=useState(true)
 useEffect(()=>{Promise.all([api('/guide'),api('/guide/faqs')]).then(([g,f])=>{setGuide(g);setFaqs(f.faqs||[])}).catch(e=>notify.error(e.message)).finally(()=>setLoading(false))},[])
 return <><Header/><main className="shell guide-page"><div className="guide-intro"><span className="eyebrow"><BookOpen size={15}/> STUDENT GUIDE</span><h1>How to use EduGuide AI</h1><p>From your entrance rank to a clearer view of historical college options. No sign-in is needed to start.</p><Link to="/predict" className="btn btn-primary">Start my guidance <ArrowRight size={17}/></Link></div>
 {loading?<Loader label="Loading guide…"/>:guide?<><div className="guide-steps">{guide.steps.map(step=><article className="guide-card" key={step.number}><span className="guide-number">{String(step.number).padStart(2,'0')}</span><div><h2>{step.title}</h2><p>{step.description}</p></div></article>)}</div><section className="guide-faq" aria-labelledby="faq-title"><h2 id="faq-title">Frequently asked questions</h2>{faqs.map(f=><details key={f.question}><summary>{f.question}</summary><p>{f.answer}</p></details>)}</section></>:<div className="inline-error">Guide could not be loaded.</div>}
 <div className="guide-trust"><ShieldCheck size={20}/><p>EduGuide is independent of KEA and COMEDK. Historical closing ranks cannot guarantee admission. <Link to="/legal/disclaimer">Learn why</Link>.</p></div></main><Footer/></>
}
