// Careers: live fresher jobs and internships, a four-year roadmap, and the latest research. Free.
import React, {useEffect, useMemo, useRef, useState} from 'react'
import {Link} from 'react-router-dom'
import {ArrowLeft, ArrowRight, ArrowUpRight, BookOpen, Briefcase, FileText, Map as MapIcon, Newspaper, Search} from 'lucide-react'
import {Footer, Header} from '../components/UI'
import {api} from '../lib/api'
import {ROADMAPS} from '../features/careers/roadmaps'
import './careers.css'

const POLL_MS = 5 * 60000          // new jobs, internships and papers every 5 minutes
const PER_PAGE = 10

/** Every item of one kind, page by page from the API (it returns at most 100 at a time). */
async function fetchAll(kind) {
  const first = await api(`/career/opportunities?kind=${kind}&limit=100`, {silent: true})
  const items = [...first.items]
  for (let offset = 100; offset < Math.min(first.total || 0, 600); offset += 100)
    items.push(...(await api(`/career/opportunities?kind=${kind}&limit=100&offset=${offset}`, {silent: true})).items)
  return {...first, items}
}

/** Page numbers: 1 … 4 5 6 … 12 */
function Pager({page, pages, onPage, label}) {
  if (pages <= 1) return null
  const nums = [...new Set([1, page - 1, page, page + 1, pages].filter(n => n >= 1 && n <= pages))].sort((a, b) => a - b)
  const go = (n, e) => { onPage(n); e.currentTarget.closest('section')?.scrollIntoView({behavior: 'smooth', block: 'start'}) }
  return <nav className="cr-pager" aria-label={label}>
    <button type="button" disabled={page === 1} onClick={e => go(page - 1, e)} aria-label="Previous page"><ArrowLeft size={16} aria-hidden="true"/></button>
    {nums.map((n, i) => <React.Fragment key={n}>{i > 0 && n - nums[i - 1] > 1 && <span aria-hidden="true">…</span>}
      <button type="button" aria-current={n === page ? 'page' : undefined} onClick={e => go(n, e)}>{n}</button></React.Fragment>)}
    <button type="button" disabled={page === pages} onClick={e => go(page + 1, e)} aria-label="Next page"><ArrowRight size={16} aria-hidden="true"/></button>
  </nav>
}
const FRESHER = new Set(['entry_level', 'internship', 'apprenticeship', 'fresher'])

/** Record that a link was opened; never delays the visitor. */
function opened(item, kind) {
  try {
    fetch('/api/v1/career/opened', {method: 'POST', keepalive: true, credentials: 'include', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({kind, title: String(item.title || '').slice(0, 300), provider: String(item.provider || '').slice(0, 150),
        url: item.source_url, domain: (item.domains || [])[0] || '', stage: item.career_stage || '', location: item.location || ''})})
  } catch { /* tracking must never break a link */ }
}

const ago = iso => {
  if (!iso) return ''
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000))
  return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`
}
const FIELDS = [
  ['software', 'Software', ['Software Engineering', 'Cloud and DevOps', 'Cybersecurity']],
  ['ai', 'AI and data', ['Artificial Intelligence', 'Data Science', 'Data Engineering']],
  ['electronics', 'Electronics', ['Embedded Systems', 'Semiconductors', 'Electrical Engineering', 'Industrial Automation', 'Telecommunications']],
  ['core', 'Mechanical and auto', ['Mechanical Engineering', 'Automotive Engineering', 'Advanced Manufacturing', 'Chemical Engineering', 'Industrial Automation']],
  ['civil', 'Civil', ['Civil Engineering', 'Infrastructure']],
]
const inField = (item, key) => key === 'all' || (item.domains || []).some(d => FIELDS.find(f => f[0] === key)[2].includes(d))
const city = loc => String(loc || '').split(',')[0].replace(/\b\w/g, c => c.toUpperCase()).trim()

/** Fresher jobs and internships, checked again every minute without disturbing the reader. */
function useLiveRoles() {
  const [state, setState] = useState({items: [], updated: null, status: 'loading'})
  const [waiting, setWaiting] = useState([])
  const known = useRef(new Set())
  useEffect(() => {
    let active = true
    const load = async first => {
      try {
        const [jobs, interns] = await Promise.all(['job', 'internship'].map(fetchAll))
        if (!active) return
        const all = [...interns.items, ...jobs.items].filter(i => FRESHER.has(i.career_stage) || i.kind === 'internship' || i.career_stage === 'unspecified')
        const fresh = all.filter(i => !known.current.has(i.id))
        fresh.forEach(i => known.current.add(i.id))
        const updated = jobs.last_collection || interns.last_collection
        if (first || window.scrollY < 400) {
          setState(old => ({items: [...fresh.map(i => ({...i, isNew: !first})), ...old.items.map(i => ({...i, isNew: false}))], updated, status: 'ready'}))
        } else if (fresh.length) {
          setWaiting(old => [...fresh, ...old])          // shown as a small "new roles" button, never pushed under the reader
          setState(old => ({...old, updated}))
        } else setState(old => ({...old, updated}))
      } catch {
        if (!active) return
        setState(old => ({...old, status: old.items.length ? 'ready' : 'error'}))
        if (first) setTimeout(() => active && load(true), 5000)     // a hiccup on first load: try again soon
      }
    }
    load(true)
    const t = setInterval(() => { if (!document.hidden) load(false) }, POLL_MS)
    return () => { active = false; clearInterval(t) }
  }, [])
  const showWaiting = () => { setState(old => ({...old, items: [...waiting.map(i => ({...i, isNew: true})), ...old.items]})); setWaiting([]) }
  return {...state, waiting, showWaiting}
}

function Roles({live}) {
  const {items, updated, status, waiting, showWaiting} = live
  const [type, setType] = useState('all')
  const [field, setField] = useState('all')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const q = query.trim().toLowerCase()
  const isIntern = i => i.kind === 'internship' || i.career_stage === 'internship'
  const list = items.filter(i => (type === 'all' || (type === 'internship' ? isIntern(i) : !isIntern(i))) && inField(i, field)
    && (!q || [i.title, i.provider, i.location, ...(i.domains || [])].join(' ').toLowerCase().includes(q)))
  const today = items.filter(i => Date.now() - new Date(i.source_date || 0).getTime() < 2 * 864e5).length
  const fields = FIELDS.map(([k, l]) => [k, l, items.filter(i => inField(i, k)).length]).filter(f => f[2] > 0)
  const reset = fn => v => { fn(v); setPage(1) }
  const pages = Math.max(1, Math.ceil(list.length / PER_PAGE)), at = Math.min(page, pages)
  return <section className="cr-sec" aria-labelledby="roles-h">
    <div className="cr-head">
      <div><h2 id="roles-h">Jobs and internships for freshers</h2>
        <p className="cr-live"><i aria-hidden="true"/>{updated ? `Live · updated ${ago(updated)}` : 'Live'} · checks for new roles every 5 minutes</p></div>
      <label className="cr-search"><Search size={16} aria-hidden="true"/><span className="cr-sr">Search roles</span>
        <input type="search" value={query} onChange={e => reset(setQuery)(e.target.value)} placeholder="Role, company or city"/></label>
    </div>
    <dl className="cr-stats">
      <div><dt>Fresher roles</dt><dd>{items.filter(i => !isIntern(i)).length}</dd></div>
      <div><dt>Internships</dt><dd>{items.filter(isIntern).length}</dd></div>
      <div><dt>Posted in 48 h</dt><dd>{today}</dd></div>
    </dl>
    <div className="cr-filters">
      <div className="cr-seg" role="group" aria-label="Type">{[['all', 'All'], ['job', 'Jobs'], ['internship', 'Internships']].map(([v, l]) =>
        <button key={v} type="button" aria-pressed={type === v} onClick={() => reset(setType)(v)}>{l}</button>)}</div>
      <div className="cr-chips" role="group" aria-label="Field">
        <button type="button" aria-pressed={field === 'all'} onClick={() => reset(setField)('all')}>All fields</button>
        {fields.map(([k, l, n]) => <button key={k} type="button" aria-pressed={field === k} onClick={() => reset(setField)(k)}>{l} <span>{n}</span></button>)}
      </div>
    </div>
    {waiting.length > 0 && <button type="button" className="cr-newpill" onClick={showWaiting}>
      {waiting.length} new {waiting.length === 1 ? 'role' : 'roles'} · show</button>}
    {status === 'loading' ? <ul className="cr-list">{[0, 1, 2, 3].map(i => <li key={i} className="cr-skel"/>)}</ul>
      : !list.length ? <p className="cr-empty">{status === 'error' ? "We couldn't reach the jobs feed. It tries again by itself." : 'No fresher roles match yet. New ones are added as employers post them.'}</p>
        : <ul className="cr-list">{list.slice((at - 1) * PER_PAGE, at * PER_PAGE).map(i => <li key={i.id} className={i.isNew ? 'new' : ''}>
          <div className="cr-main"><b>{i.title}</b><span>{[i.provider, city(i.location), isIntern(i) ? 'Internship' : i.career_stage === 'entry_level' ? 'Entry level' : null, (i.domains || [])[0]].filter(Boolean).join(' · ')}</span></div>
          <span className="cr-age">{i.isNew ? 'New' : ago(i.source_date || i.observed_at)}</span>
          <a className="cr-apply" href={i.source_url} target="_blank" rel="noopener noreferrer" onClick={() => opened(i, isIntern(i) ? 'internship' : 'job')}>Apply<ArrowUpRight size={15} aria-hidden="true"/></a>
        </li>)}</ul>}
    <div className="cr-foot"><span>{list.length ? `${(at - 1) * PER_PAGE + 1}–${Math.min(at * PER_PAGE, list.length)} of ${list.length}` : ''}</span><Pager page={at} pages={pages} onPage={setPage} label="Roles pages"/></div>
    <p className="cr-fine">From employers' own career pages. Always confirm the role on their site before applying, and never pay anyone for a job.</p>
  </section>
}

function Roadmap({onJobs}) {
  const [key, setKey] = useState(ROADMAPS[0].key)
  const [step, setStep] = useState(0)
  const map = ROADMAPS.find(r => r.key === key)
  const [demand, setDemand] = useState([])
  useEffect(() => {
    let active = true
    setDemand([])
    api('/career/market-intelligence?domain=' + encodeURIComponent(map.domain), {silent: true})
      .then(r => active && setDemand((r.skills || []).map(s => s.name.toLowerCase()))).catch(() => {})
    return () => { active = false }
  }, [map.domain])
  const wanted = skill => demand.some(d => d.length > 1 && (skill.toLowerCase().includes(d) || d.includes(skill.toLowerCase().split(' ')[0])))
  const stops = [...map.years.map((y, i) => ({short: `Year ${i + 1}`, ...y})), {short: 'Apply', label: 'After Year 4', focus: 'Start applying'}]
  const cur = stops[step], last = stops.length - 1
  const keys = e => {
    if (e.key === 'ArrowRight') { e.preventDefault(); setStep(s => Math.min(last, s + 1)) }
    if (e.key === 'ArrowLeft') { e.preventDefault(); setStep(s => Math.max(0, s - 1)) }
  }
  return <section className="cr-sec" aria-labelledby="map-h">
    <div className="cr-head">
      <div><h2 id="map-h">Your four-year roadmap</h2><p className="cr-sub">Pick your field, then go year by year.</p></div>
      <label className="cr-pick"><span className="cr-sr">Field</span>
        <select value={key} onChange={e => { setKey(e.target.value); setStep(0) }}>{ROADMAPS.map(r => <option key={r.key} value={r.key}>{r.title}</option>)}</select></label>
    </div>
    <p className="cr-for">Good for <b>{map.branches}</b> · First jobs: {map.roles.slice(0, 3).join(', ')}</p>

    <div className="rm-track" role="tablist" aria-label="Roadmap stages" onKeyDown={keys} style={{'--rm-fill': `${(step / last) * 100}%`}}>
      <div className="rm-line" aria-hidden="true"><i/></div>
      {stops.map((s, i) => <button key={s.short} type="button" role="tab" aria-selected={step === i} tabIndex={step === i ? 0 : -1}
        className={i < step ? 'done' : i === step ? 'on' : ''} onClick={() => setStep(i)}>
        <span className="rm-dot">{i === last ? <ArrowRight size={16} aria-hidden="true"/> : i + 1}</span>
        <span className="rm-name">{s.short}</span>
      </button>)}
    </div>

    <div className="rm-panel" role="tabpanel" key={key + step} aria-live="polite">
      <p className="rm-kicker">{cur.label}</p>
      <h3>{cur.focus}</h3>
      {step < last ? <div className="rm-grid">
        <div className="rm-box"><p className="cr-k">Learn</p>
          <ul className="cr-skills">{cur.learn.map((s, i) => <li key={s} style={{'--i': i}} className={wanted(s) ? 'hot' : ''} title={wanted(s) ? 'Employers are asking for this now' : undefined}>{s}</li>)}</ul></div>
        <div className="rm-box"><p className="cr-k">Build</p><p>{cur.build}</p></div>
        <div className="rm-box"><p className="cr-k">You're on track when</p><p>{cur.milestone}</p></div>
      </div> : <div className="rm-grid rm-apply">
        <div className="rm-box"><p className="cr-k">Roles to apply for</p><ul className="cr-skills">{map.roles.map((r, i) => <li key={r} style={{'--i': i}}>{r}</li>)}</ul></div>
        <div className="rm-box"><p className="cr-k">Where</p><p>Campus placements from Year 4, plus off-campus roles from employers' own career pages.</p>
          <button type="button" className="rm-jobs" onClick={onJobs}>See live fresher roles<ArrowRight size={16} aria-hidden="true"/></button></div>
      </div>}
      <div className="rm-nav">
        <button type="button" disabled={step === 0} onClick={() => setStep(step - 1)}><ArrowLeft size={16} aria-hidden="true"/>{step > 0 ? stops[step - 1].short : 'Back'}</button>
        <span>{step + 1} of {stops.length}</span>
        <button type="button" disabled={step === last} onClick={() => setStep(step + 1)}>{step < last ? stops[step + 1].short : 'Done'}<ArrowRight size={16} aria-hidden="true"/></button>
      </div>
    </div>
    {demand.length > 0 && <p className="cr-fine"><span className="cr-hotkey"/> Skills with a black dot appear in current job posts for {map.title.toLowerCase()}.</p>}
  </section>
}

function Reading() {
  const [rows, setRows] = useState(null)
  const [updated, setUpdated] = useState(null)
  const [kind, setKind] = useState('research')
  const [page, setPage] = useState(1)
  useEffect(() => {
    let active = true
    const load = () => Promise.all(['research', 'news'].map(fetchAll))
      .then(([r, n]) => { if (!active) return
        const byDate = list => [...list].sort((a, b) => String(b.source_date || '').localeCompare(String(a.source_date || '')))
        setRows({research: byDate(r.items), news: byDate(n.items)}); setUpdated(r.last_collection || n.last_collection) })
      .catch(() => active && setRows(old => old || {research: [], news: []}))
    load()
    const t = setInterval(() => { if (!document.hidden) load() }, POLL_MS)
    return () => { active = false; clearInterval(t) }
  }, [])
  const list = rows?.[kind] || []
  const pages = Math.max(1, Math.ceil(list.length / PER_PAGE)), at = Math.min(page, pages)
  return <section className="cr-sec" aria-labelledby="read-h">
    <div className="cr-head"><div><h2 id="read-h">Research and news</h2>
      <p className="cr-live"><i aria-hidden="true"/>{updated ? `Updated ${ago(updated)}` : 'Live'} · new papers every 5 minutes</p></div>
      <div className="cr-seg" role="group" aria-label="Type">{[['research', `Papers${rows ? ' ' + rows.research.length : ''}`], ['news', `News${rows ? ' ' + rows.news.length : ''}`]].map(([v, l]) =>
        <button key={v} type="button" aria-pressed={kind === v} onClick={() => { setKind(v); setPage(1) }}>{l}</button>)}</div></div>
    {!rows ? <ul className="cr-list">{[0, 1, 2].map(i => <li key={i} className="cr-skel"/>)}</ul>
      : !list.length ? <p className="cr-empty">Nothing here yet. New items are added as they are published.</p>
      : <ul className="cr-list cr-read">{list.slice((at - 1) * PER_PAGE, at * PER_PAGE).map(i => <li key={i.id}>
        {kind === 'research' ? <FileText size={18} aria-hidden="true"/> : <Newspaper size={18} aria-hidden="true"/>}
        <a href={i.source_url} target="_blank" rel="noopener noreferrer" onClick={() => opened(i, kind)}><b>{i.title}</b><span>{[i.provider, (i.domains || [])[0], ago(i.source_date)].filter(Boolean).join(' · ')}</span></a>
      </li>)}</ul>}
    <div className="cr-foot"><span>{list.length ? `${(at - 1) * PER_PAGE + 1}–${Math.min(at * PER_PAGE, list.length)} of ${list.length}` : ''}</span><Pager page={at} pages={pages} onPage={setPage} label="Reading pages"/></div>
  </section>
}

const VIEWS = [['jobs', 'Opportunities', Briefcase], ['roadmap', 'Career roadmap', MapIcon], ['reading', 'Research and news', BookOpen]]

export default function CareerIntelligence() {
  const live = useLiveRoles()                    // keeps checking for new roles whichever tab is open
  const [view, setView] = useState(() => VIEWS.some(v => v[0] === location.hash.slice(1)) ? location.hash.slice(1) : 'jobs')
  const [seen, setSeen] = useState(() => new Set([view]))
  const go = v => { setView(v); setSeen(s => new Set(s).add(v)); history.replaceState(null, '', '#' + v) }
  const count = live.items.length
  return <><Header/><main className="cr" id="main">
    <header className="cr-hero">
      <p className="cr-eyebrow">Free career intelligence</p>
      <h1>Explore your interests.<br/><span>Discover your direction.</span></h1>
      <p>Live fresher jobs and internships, a year-by-year roadmap for your branch, and the latest in engineering.</p>
    </header>
    <div className="cr-tabs" role="tablist" aria-label="Careers">
      {VIEWS.map(([v, l, Icon]) => <button key={v} type="button" role="tab" aria-selected={view === v} onClick={() => go(v)}>
        <Icon size={19} aria-hidden="true"/><span>{l}</span>{v === 'jobs' && count > 0 && <em>{count}</em>}
        {v === 'jobs' && live.waiting.length > 0 && view !== 'jobs' && <i className="cr-dot" aria-label="New roles"/>}
      </button>)}
    </div>
    {VIEWS.map(([v]) => seen.has(v) && <div key={v} className="cr-view" hidden={view !== v}>
      {v === 'jobs' ? <Roles live={live}/> : v === 'roadmap' ? <Roadmap onJobs={() => go('jobs')}/> : <Reading/>}
    </div>)}
    <section className="cr-cta"><p>Choosing a college for your branch?</p><Link className="btn btn-primary" to="/predict">Find my colleges<ArrowRight size={17} aria-hidden="true"/></Link></section>
  </main><Footer/></>
}
