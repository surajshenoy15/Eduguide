import React, {useEffect, useRef, useState} from 'react'
import {Link, useParams} from 'react-router-dom'
import {ArrowLeft, BookOpen, Bot, Send, ShieldCheck, Square, WifiOff} from 'lucide-react'
import {Header, notify, Skeleton} from '../components/UI'
import {api,formatRank} from '../lib/api'

const SUGGESTIONS = [
  'What do Safer, Target and Reach mean?',
  'How can I compare branches based on my interests?',
  'What must I verify during official counselling?'
]

function SourceFacts({context}) {
  if (!context) return null
  return <aside className="chat-source-panel" aria-label="Verified report context">
    <div className="chat-source-title"><BookOpen size={16}/> Your purchased report</div>
    <p>{context.exam} · Rank {formatRank(context.rank)} · {context.category}</p>
    {context.is_demo&&<p className="chat-demo-note">Demo only: these records are synthetic, not official cutoffs.</p>}
    {!context.sources?.length&&<p>No matching historical cutoff records available. The assistant cannot establish admission feasibility without verified data.</p>}
    {context.sources?.slice(0,6).map((source,i)=><div className="chat-source" key={i}>
      <strong>{source.college}</strong><span>{source.branch}</span>
      <small>{source.year} · {source.round} · Historical closing rank {formatRank(source.closing_rank)}</small>
      {source.source_url&&<a href={source.source_url} target="_blank" rel="noopener noreferrer">Official source</a>}
    </div>)}
    <small className="chat-disclaimer">{context.disclaimer}</small>
  </aside>
}

function parseEvents(text, handleEvent) {
  const blocks = text.split('\n\n')
  const rest = blocks.pop() || ''
  for (const block of blocks) {
    let event = 'message', data = ''
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      if (line.startsWith('data:')) data += line.slice(5).trim()
    }
    if (data) {
      let parsed
      try { parsed = JSON.parse(data) } catch { continue }
      handleEvent(event, parsed)
    }
  }
  return rest
}

export default function ReportChat() {
  const {id} = useParams()
  const [sessionId,setSessionId] = useState(null)
  const [messages,setMessages] = useState([])
  const [context,setContext] = useState(null)
  const [used,setUsed] = useState(0)
  const [limit,setLimit] = useState(20)
  const [question,setQuestion] = useState('')
  const [loading,setLoading] = useState(true)
  const [sending,setSending] = useState(false)
  const [error,setError] = useState('')
  const controller = useRef(null)
  const listEnd = useRef(null)
  useEffect(()=>{
    let active = true
    setLoading(true)
    api('/chat/sessions',{method:'POST',body:{prediction_id:id}})
      .then(async session=>{
        const history = await api('/chat/'+session.id+'/history')
        if (active) {
          setSessionId(session.id)
          setMessages(history.messages || [])
          setContext(history.report_context)
          setUsed(history.used_today)
          setLimit(history.limit_per_day)
        }
      }).catch(e=>{if(active){setError(e.message); notify.error(e.message)}})
      .finally(()=>{if(active)setLoading(false)})
    return ()=>{active=false;controller.current?.abort()}
  },[id])
  useEffect(()=>{listEnd.current?.scrollIntoView({behavior:'smooth',block:'end'})},[messages])

  const stop = ()=>controller.current?.abort()
  const submit = async event=>{
    event?.preventDefault()
    const text = question.trim()
    if (!sessionId || sending || text.length<3 || text.length>1000) return
    if (used>=limit) {notify.error('Daily question limit reached');return}
    const messageId = 'local-'+Date.now()
    setQuestion('')
    setError('')
    setSending(true)
    setMessages(old=>[...old,{id:messageId+'-user',role:'user',content:text},
                                  {id:messageId,role:'assistant',content:''}])
    const abort = new AbortController()
    controller.current = abort
    let done=false
    try {
      const res = await fetch('/api/v1/chat/'+sessionId+'/messages/stream',{
        method:'POST',credentials:'include',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({question:text}),signal:abort.signal})
      if (!res.ok) {
        const data=await res.json().catch(()=>({}))
        throw Error(typeof data.detail==='string'?data.detail:'Chat request failed ('+res.status+')')
      }
      if (!res.body) throw Error('Streaming is not supported in this browser')
      setUsed(v=>v+1)
      const reader=res.body.getReader(),decoder=new TextDecoder()
      let pending=''
      const onEvent=(name,data)=>{
        if(name==='meta')setContext(data)
        if(name==='delta')setMessages(old=>old.map(m=>m.id===messageId?{...m,content:m.content+(data.text||'')}:m))
        if(name==='done')done=true
        if(name==='error')throw Error(data.message||'The assistant stopped responding')
      }
      while(true){
        const {done:finished,value}=await reader.read()
        if(finished)break
        pending+=decoder.decode(value,{stream:true}).replace(/\r\n/g,'\n')
        pending=parseEvents(pending,onEvent)
      }
      if (!done)throw Error('The response ended before completion. Please retry.')
    } catch(e) {
      if(e.name!=='AbortError'){setError(e.message);notify.error(e.message)}
      else notify.info('Response stopped')
      setMessages(old=>old.map(m=>m.id===messageId && !m.content?{...m,content:'No answer received. You can try again.'}:m))
    } finally {
      setSending(false)
      controller.current=null
    }
  }
  return <><Header/><main className="shell chat-page">
    <Link to={'/report/'+id} className="back-link"><ArrowLeft size={16}/> Back to report</Link>
    <div className="chat-page-heading"><span className="eyebrow"><Bot size={15}/> QWEN AI ASSISTANT</span>
      <h1>Ask about your report</h1>
      <p>Explore branches and understand historical cutoff comparisons. Answers are guidance, not admission decisions.</p>
    </div>
    {loading?<Skeleton/>:error&&!sessionId?<div className="empty-state"><WifiOff size={26}/><h2>Assistant not available</h2><p>{error}</p><Link to={'/report/'+id}>Return to your report</Link></div>:
    <div className="chat-layout">
      <section className="chat-thread" aria-label="Assistant conversation">
        <div className="chat-status"><ShieldCheck size={17}/> Private report-aware conversation <span>{Math.max(0,limit-used)} questions remaining today</span></div>
        <div className="chat-messages" role="log" aria-live="polite" aria-relevant="additions text">
          {!messages.length&&<div className="chat-intro"><Bot size={30}/><h2>What would you like to understand?</h2><p>Ask questions about the college and branch options in your purchased report.</p><div className="chat-prompts">{SUGGESTIONS.map(s=><button key={s} type="button" onClick={()=>setQuestion(s)}>{s}</button>)}</div></div>}
          {messages.map(m=><div className={'chat-bubble '+(m.role==='user'?'from-user':'from-ai')} key={m.id}>
            <span>{m.role==='user'?'You':'Namma College'}</span>
            <p>{m.content||(sending?'Preparing your answer…':'')}</p>
          </div>)}
          <div ref={listEnd}/>
        </div>
        {error&&<p className="chat-error" role="alert">{error}</p>}
        <form className="chat-compose" onSubmit={submit}>
          <label htmlFor="chat-question">Your question</label>
          <textarea id="chat-question" value={question} onChange={e=>setQuestion(e.target.value)}
             maxLength={1000} rows={2} placeholder="Ask about your report or branch choices…"
             disabled={sending||used>=limit}/>
          <div className="chat-compose-actions"><small>Never rely on AI for confirmed allotment or eligibility decisions.</small>
            {sending?<button type="button" className="btn btn-secondary" onClick={stop}><Square size={15}/> Stop</button>:
            <button type="submit" className="btn btn-primary" disabled={!sessionId||question.trim().length<3||used>=limit}><Send size={16}/> Send</button>}
          </div>
        </form>
      </section>
      <SourceFacts context={context}/>
    </div>}
  </main></>
}
