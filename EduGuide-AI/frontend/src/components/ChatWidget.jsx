import React, {useEffect, useRef, useState} from 'react'
import {useLocation} from 'react-router-dom'
import {MessageCircle, X, Send, GraduationCap, RotateCcw, Minus} from 'lucide-react'
import {assistantContext} from '../lib/assistant'
import './chat-widget.css'

const STORAGE_KEY = 'eduguide-assistant-v1'
const TIMEOUT_MS = 30000
const GREETING = {role: 'assistant', content: "Hi! I'm the **Namma College assistant**.\nAsk me anything about KCET/COMEDK admissions, choosing a branch, careers, or using Namma College."}
const SUGGESTIONS = [
  'How do I find my colleges?',
  'What do Safer, Target and Reach mean?',
  'Should I choose CSE or ECE?',
  'How does KCET counselling work?',
]

// Minimal, safe Markdown: **bold**, _italic_, `code`, bullet and numbered lists.
function inline(text, keyBase) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|_[^_]+_)/g)
  return parts.map((p, i) => {
    const k = keyBase + '-' + i
    if (/^\*\*[^*]+\*\*$/.test(p)) return <strong key={k}>{p.slice(2, -2)}</strong>
    if (/^`[^`]+`$/.test(p)) return <code key={k}>{p.slice(1, -1)}</code>
    if (/^_[^_]+_$/.test(p)) return <em key={k}>{p.slice(1, -1)}</em>
    return p
  })
}
function Markdown({text}) {
  const blocks = []
  let list = null
  text.split('\n').forEach((line, i) => {
    const bullet = line.match(/^\s*[-*•]\s+(.*)/)
    const numbered = line.match(/^\s*\d+[.)]\s+(.*)/)
    if (bullet || numbered) {
      const type = bullet ? 'ul' : 'ol'
      if (!list || list.type !== type) { list = {type, items: []}; blocks.push(list) }
      list.items.push((bullet || numbered)[1])
    } else {
      list = null
      if (line.trim()) blocks.push({type: 'p', text: line})
    }
  })
  return blocks.map((b, i) => {
    if (b.type === 'p') return <p key={i}>{inline(b.text, i)}</p>
    const Tag = b.type
    return <Tag key={i}>{b.items.map((it, j) => <li key={j}>{inline(it, i + '-' + j)}</li>)}</Tag>
  })
}

function loadHistory() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORAGE_KEY))
    if (Array.isArray(saved) && saved.length) return saved
  } catch {}
  return [GREETING]
}

export default function ChatWidget() {
  const {pathname} = useLocation()
  const [open, setOpen] = useState(false)
  const [messages, setMessages] = useState(loadHistory)
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [unread, setUnread] = useState(false)
  const listRef = useRef(null)
  const inputRef = useRef(null)
  const abortRef = useRef(null)
  const openRef = useRef(open)
  openRef.current = open

  useEffect(() => { sessionStorage.setItem(STORAGE_KEY, JSON.stringify(messages.slice(-30))) }, [messages])
  useEffect(() => { const el = listRef.current; if (el) el.scrollTop = el.scrollHeight }, [messages, open])
  useEffect(() => { if (open) { setUnread(false); setTimeout(() => inputRef.current?.focus(), 120) } }, [open])
  useEffect(() => {
    if (!open) return
    const onKey = e => { if (e.key === 'Escape') setOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])
  useEffect(() => () => abortRef.current?.abort(), [])

  // Any page can open the assistant, with or without a question (see lib/assistant.js).
  const askRef = useRef(null)
  useEffect(() => {
    const onAsk = e => { setOpen(true); if (e.detail?.question) askRef.current?.(e.detail.question, e.detail.compare) }
    window.addEventListener('eduguide:ask', onAsk)
    return () => window.removeEventListener('eduguide:ask', onAsk)
  }, [])
  askRef.current = ask

  // Staff pages and the dedicated report chat have their own tools.
  if (pathname.startsWith('/admin') || pathname.endsWith('/chat')) return null

  async function ask(question, compare = null) {
    const q = question.trim()
    if (!q || busy) return
    setInput('')
    const history = [...messages, {role: 'user', content: q}]
    setMessages([...history, {role: 'assistant', content: '', pending: true}])
    setBusy(true)
    const controller = new AbortController()
    abortRef.current = controller
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS)
    const update = (content, extra = {}) => setMessages(m => [...m.slice(0, -1), {role: 'assistant', content, ...extra}])
    let text = ''
    try {
      const payload = history.filter(m => m !== GREETING && m.content && !m.error).map(({role, content}) => ({role, content})).slice(-38)
      const about = assistantContext()
      const res = await fetch('/api/v1/assistant/chat', {
        method: 'POST', credentials: 'include', signal: controller.signal,
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({messages: about ? [{role: 'user', content: about}, ...payload] : payload, ...(compare ? {compare} : {})}),
      })
      if (!res.ok) {
        let detail = ''
        try { detail = (await res.json()).detail } catch {}
        throw Error(typeof detail === 'string' && detail ? detail : 'The assistant is unavailable right now.')
      }
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      for (;;) {
        const {done, value} = await reader.read()
        if (done) break
        text += decoder.decode(value, {stream: true})
        update(text, {pending: true})
      }
      update(text || 'Sorry, I could not come up with an answer. Please try rephrasing.')
      if (!openRef.current) setUnread(true)
    } catch (err) {
      const msg = err.name === 'AbortError' ? 'That took too long — please try again.' : (err.message || 'Something went wrong.')
      update(text ? text : msg, text ? {} : {error: true})
    } finally {
      clearTimeout(timer)
      setBusy(false)
    }
  }

  function reset() {
    abortRef.current?.abort()
    setMessages([GREETING])
    setBusy(false)
  }

  const showSuggestions = messages.length === 1 && !busy

  return <div className={'egc ' + (open ? 'egc-open' : '')}>
    {open && <section className="egc-panel" role="dialog" aria-label="Namma College assistant">
      <header className="egc-head">
        <div className="egc-avatar"><GraduationCap size={18}/></div>
        <div className="egc-title">
          <strong>Namma College Assistant</strong>
          <span><i className="egc-dot"/>Online · replies in seconds</span>
        </div>
        <button className="egc-icon" onClick={reset} title="New conversation" aria-label="New conversation"><RotateCcw size={16}/></button>
        <button className="egc-icon" onClick={() => setOpen(false)} title="Minimise" aria-label="Minimise chat"><Minus size={18}/></button>
      </header>

      <div className="egc-body" ref={listRef} aria-live="polite">
        {messages.map((m, i) => <div key={i} className={`egc-msg egc-${m.role} ${m.error ? 'egc-error' : ''}`}>
          {m.role === 'assistant' && <div className="egc-mini"><GraduationCap size={12}/></div>}
          <div className="egc-bubble">
            {m.pending && !m.content
              ? <span className="egc-typing" aria-label="Assistant is typing"><i/><i/><i/></span>
              : <Markdown text={m.content}/>}
          </div>
        </div>)}
        {showSuggestions && <div className="egc-suggest">
          {SUGGESTIONS.map(s => <button key={s} onClick={() => ask(s)}>{s}</button>)}
        </div>}
      </div>

      <form className="egc-input" onSubmit={e => { e.preventDefault(); ask(input) }}>
        <textarea ref={inputRef} rows={1} value={input} maxLength={2000}
          placeholder="Ask anything…" aria-label="Your question"
          onChange={e => setInput(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(input) } }}/>
        <button type="submit" className="egc-send" disabled={busy || !input.trim()} aria-label="Send"><Send size={17}/></button>
      </form>
      <p className="egc-foot">Check admission details with KEA or COMEDK.</p>
    </section>}

    <button className="egc-launcher" onClick={() => setOpen(o => !o)}
      aria-label={open ? 'Close assistant' : 'Open Namma College assistant'} aria-expanded={open}>
      {open ? <X size={24}/> : <MessageCircle size={25}/>}
      {!open && unread && <span className="egc-badge"/>}
      {!open && <span className="egc-hint">Ask Namma College</span>}
    </button>
  </div>
}
