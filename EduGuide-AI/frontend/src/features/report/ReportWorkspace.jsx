// The paid report as one workspace: Colleges, My list and Compare, with the assistant on every part.
import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react'
import {Link, useParams, useSearchParams} from 'react-router-dom'
import {Building2, Check, Columns2, Download, ListOrdered, Mail, MessageCircle, Plus, X} from 'lucide-react'
import LoadingScreen from '../../components/LoadingScreen'
import SignIn from '../../components/SignIn'
import {Header, notify, useAuth} from '../../components/UI'
import {BrandLoader} from '../../components/Motion'
import {askAssistant, setAssistantContext} from '../../lib/assistant'
import {api, formatRank} from '../../lib/api'
import Colleges from './Colleges'
import Compare from './Compare'
import MyList from './MyList'
import {branchInfo} from '../start/branches'
import {GROUP_COPY, MAX_COMPARE, MAX_LIST, against, fmt, lakh, placeOf, range, rupee, saveFile, toSeat} from './shared'
import './report.css'
import './workspace.css'

const PARTS = [['colleges', 'Colleges', Building2], ['list', 'My list', ListOrdered], ['compare', 'Compare', Columns2]]
const compareKey = id => 'eduguide_compare_' + id
const savedCompare = id => { try { return JSON.parse(sessionStorage.getItem(compareKey(id)) || '[]') } catch { return [] } }

/** A panel from the right (from the bottom on phones). Esc closes it and focus goes back. */
export function Sheet({title, onClose, children}) {
  const closeButton = useRef(null)
  const closeRef = useRef(onClose)
  closeRef.current = onClose
  useEffect(() => {
    const before = document.activeElement
    closeButton.current?.focus()
    const onKey = e => { if (e.key === 'Escape') closeRef.current() }
    document.addEventListener('keydown', onKey)
    document.body.classList.add('rw-locked')
    return () => { document.removeEventListener('keydown', onKey); document.body.classList.remove('rw-locked'); before?.focus?.() }
  }, [])
  return <div className="rw-scrim" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
    <section className="rw-sheet" role="dialog" aria-modal="true" aria-label={title}>
      <header className="rw-sheet-head"><h2>{title}</h2><button ref={closeButton} type="button" className="rw-icon" onClick={onClose} aria-label="Close"><X size={20}/></button></header>
      <div className="rw-sheet-body">{children}</div>
    </section>
  </div>
}

function About({facts: f}) {
  const rows = [
    f.nirf && ['NIRF rank, engineering', `${f.nirf.band} in India (${f.nirf.year})`, f.nirf.url],
    f.placement?.median_inr && ['Median salary', `${lakh(f.placement.median_inr)} a year (${f.placement.year})`, f.placement.url],
    f.placement?.placed_percent && ['Graduates placed', `${f.placement.placed_percent}% (${f.placement.year})`, f.placement.url],
    f.demand && ['Demand', `Top ${f.demand.top_percent}% of colleges in this exam (${f.demand.year})`],
    f.fee && ['Yearly fee', `${rupee(f.fee.annual_inr)} (${f.fee.year})`, f.fee.url],
    f.seats && ['Seats in this branch', `${f.seats.total} (${f.seats.year})`],
    f.branches && ['Branches with seats', `${f.branches} (2025)`],
  ].filter(Boolean)
  if (!rows.length) return null
  return <section className="rw-detail-box"><h3>About the college</h3><dl className="rw-facts">{rows.map(([label, value, url]) =>
    <div key={label}><dt>{label}</dt><dd>{value}{url && <> <a href={url} target="_blank" rel="noopener noreferrer" aria-label={'Source for ' + label}>source</a></>}</dd></div>)}</dl>
    {f.placement && <p className="rw-fine">Placement figures are for the whole college, not one branch.</p>}
    {f.page && <p><a href={f.page} target="_blank" rel="noopener noreferrer">College page on COMEDK</a></p>}</section>
}

function SeatDetail({seat, rank, choice, add, remove}) {
  return <>
    <p className="rw-detail-prog">{seat.branch}</p>
    <p className="rw-detail-meta">{placeOf(seat)}</p>
    <div className="rw-detail-acts"><button type="button" className={'rw-btn' + (choice ? '' : ' primary')} onClick={() => (choice ? remove(seat.id) : add(seat.id))}>
      {choice ? <><Check size={17} aria-hidden="true"/>Choice {choice} in My list. Remove</> : <><Plus size={17} aria-hidden="true"/>Add to My list</>}</button></div>
    <section className="rw-detail-box"><h3>Your chance: {seat.band}</h3><p>{GROUP_COPY[seat.band].help}</p>
      {seat.estimate != null && <p>We expect it to close around <b>{fmt(seat.estimate)}</b>{range(seat) && <>, most likely between {range(seat)}</>}. Your rank is <b>{fmt(rank)}</b>. This is an estimate from past years, not a promise of a seat.</p>}</section>
    <section className="rw-detail-box"><h3>Published closing ranks</h3>
      {seat.history.length ? <table className="rw-table"><thead><tr><th scope="col">Year</th><th scope="col">Round</th><th scope="col">Closing rank</th><th scope="col">You</th></tr></thead>
        <tbody>{seat.history.map(h => <tr key={h.year + '-' + h.round}><td>{h.year}</td><td>{h.round}</td><td>{fmt(h.rank)}</td><td>{Number(rank) <= Number(h.rank) ? 'Inside' : 'After'}</td></tr>)}</tbody></table>
        : <p>{fmt(seat.last)} in {seat.year}. {against(rank, seat.last)}.</p>}</section>
    <About facts={seat.facts}/>
  </>
}

export default function ReportWorkspace() {
  const {id} = useParams()
  const {user} = useAuth()
  const [params, setParams] = useSearchParams()
  const part = PARTS.some(([key]) => key === params.get('part')) ? params.get('part') : 'colleges'
  const [report, setReport] = useState(null)
  const [error, setError] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [order, setOrder] = useState([])
  const [compareIds, setCompareIds] = useState(() => savedCompare(id))
  const [openId, setOpenId] = useState(null)
  const [toast, setToast] = useState(null)
  const [working, setWorking] = useState('')
  const saved = useRef([])
  const queue = useRef(Promise.resolve())

  useEffect(() => {
    let active = true
    setError(null); setReport(null)
    api('/predictions/' + id).then(r => {
      if (!active) return
      setReport(r)
      saved.current = r.result?.shortlist_programme_ids || []
      setOrder(saved.current)
      setAssistantContext(`I am looking at my ${r.exam} report. My ${r.exam} rank is ${r.rank}, category ${r.category}, round ${r.round_no}.`)
    }).catch(e => { if (active) setError(e) })
    return () => { active = false; setAssistantContext('') }
  }, [id, attempt, user?.id])

  const seats = useMemo(() => (report?.result?.recommendations || []).map(toSeat), [report])
  const byId = useMemo(() => new Map(seats.map(s => [s.id, s])), [seats])
  const listed = useMemo(() => new Set(order), [order])

  const say = useCallback((text, undo) => setToast({text, undo}), [])
  useEffect(() => { if (!toast) return; const t = setTimeout(() => setToast(null), 5000); return () => clearTimeout(t) }, [toast])
  useEffect(() => { try { sessionStorage.setItem(compareKey(id), JSON.stringify(compareIds)) } catch { /* private mode */ } }, [id, compareIds])

  // Change the list at once, then save in order; if saving fails, go back to what the server has.
  const saveOrder = next => {
    setOrder(next)
    queue.current = queue.current.then(() => api(`/predictions/${id}/shortlist`, {method: 'PUT', body: {programme_ids: next}, silent: true}))
      .then(r => { saved.current = r.programme_ids })
      .catch(e => { setOrder(saved.current); notify.error('Your list was not saved. ' + e.message) })
  }
  const add = seatId => {
    if (listed.has(seatId)) return
    if (order.length >= MAX_LIST) return say(`Your list is full. It holds ${MAX_LIST} choices.`)
    saveOrder([...order, seatId])
    say(`Added as choice ${order.length + 1}`, () => saveOrder(order))
  }
  const remove = seatId => {
    saveOrder(order.filter(x => x !== seatId))
    setCompareIds(old => old.filter(x => x !== seatId))
    say('Removed from My list', () => saveOrder(order))
  }
  const move = (seatId, by) => {
    const from = order.indexOf(seatId), to = from + by
    if (from < 0 || to < 0 || to >= order.length) return
    const next = [...order];
    [next[from], next[to]] = [next[to], next[from]]
    saveOrder(next)
  }
  const toggleCompare = seatId => {
    if (compareIds.includes(seatId)) return setCompareIds(compareIds.filter(x => x !== seatId))
    if (compareIds.length >= MAX_COMPARE) return say(`You can compare ${MAX_COMPARE} at a time. Unselect one first.`)
    setCompareIds([...compareIds, seatId])
  }
  const goPart = next => { setParams({part: next}, {replace: true}); window.scrollTo({top: 0}) }

  async function run(kind) {
    if (working) return
    setWorking(kind)
    try {
      if (kind === 'pdf') await saveFile(await api(`/reports/${id}/pdf`, {raw: true}), 'NammaCollege-report.pdf')
      else say('Sent to ' + (await api(`/reports/${id}/email`, {method: 'POST'})).email)
    } catch (e) { notify.error(e.message) } finally { setWorking('') }
  }

  if (error?.status === 401) return <div className="rw"><Header/><main className="rw-wrap rw-main"><SignIn title="Sign in to open this report"/></main></div>
  if (error) return <div className="rw"><Header/><main className="rw-wrap rw-main"><div className="rw-empty" role="alert">
    <h2>{error.status === 410 ? 'This report was refunded' : "We couldn't open this report"}</h2><p>{error.message}</p>
    <div className="rw-state-acts center">{![401, 403, 404, 410].includes(error.status) && <button type="button" className="rw-btn primary" onClick={() => setAttempt(n => n + 1)}>Try again</button>}
      <Link className="rw-btn" to="/my-predictions">My reports</Link></div></div></main></div>
  if (!report) return <div className="rw"><Header/><LoadingScreen title="Opening your report" overlay={false} steps={['Loading your colleges', 'Adding college facts', 'Getting your list ready']} every={900}/></div>

  const result = report.result || {}
  const rows = order.map(x => byId.get(x)).filter(Boolean)
  const compared = compareIds.map(x => byId.get(x)).filter(Boolean)
  const openSeat = openId && byId.get(openId)
  const where = report.location && report.location !== 'Any' ? report.location : 'Anywhere in Karnataka'
  const counts = {list: rows.length, compare: compared.length}
  const shared = {report, add, remove, move, open: setOpenId, goPart, listed, compareIds: compared.map(s => s.id), toggleCompare, say}
  const onTabKey = e => {
    const step = {ArrowRight: 1, ArrowLeft: -1}[e.key]
    if (!step) return
    e.preventDefault()
    const next = PARTS[(PARTS.findIndex(([k]) => k === part) + step + PARTS.length) % PARTS.length][0]
    goPart(next)
    setTimeout(() => document.getElementById('rw-tab-' + next)?.focus(), 0)
  }

  return <div className="rw">
    <Header/>
    <header className="rw-head"><div className="rw-wrap rw-head-in">
      <div><h1>{report.exam} rank {formatRank(report.rank)}</h1>
        <p className="rw-scope">{[result.selected_branches?.length > 1 ? result.selected_branches.map(b => branchInfo(b).short).join(' and ') : result.selected_branch_label, report.category, `Round ${report.round_no}`, where].filter(Boolean).join(' · ')}</p></div>
      <div className="rw-head-acts">
        <button type="button" className="rw-btn" onClick={() => run('pdf')} disabled={Boolean(working)}>{working === 'pdf' ? <BrandLoader small/> : <Download size={17} aria-hidden="true"/>}Full report PDF</button>
        <button type="button" className="rw-btn" onClick={() => run('email')} disabled={Boolean(working)}>{working === 'email' ? <BrandLoader small/> : <Mail size={17} aria-hidden="true"/>}Email it to me</button>
      </div>
    </div></header>

    <nav className="rw-parts" aria-label="Report"><div className="rw-parts-in">
      <div className="rw-tabs" role="tablist" aria-label="Report parts" onKeyDown={onTabKey}>{PARTS.map(([key, label, Icon]) =>
        <button key={key} id={'rw-tab-' + key} type="button" role="tab" aria-selected={part === key} aria-controls="rw-panel" tabIndex={part === key ? 0 : -1}
          className={'rw-part' + (part === key ? ' on' : '')} onClick={() => goPart(key)}><Icon size={20} aria-hidden="true"/><span>{label}</span>{counts[key] > 0 && <em>{counts[key]}</em>}</button>)}</div>
      <button type="button" className="rw-part rw-part-ask" onClick={() => askAssistant()}><MessageCircle size={20} aria-hidden="true"/><span>Ask AI</span></button>
    </div></nav>

    <main className="rw-main" id="rw-panel" role="tabpanel" aria-labelledby={'rw-tab-' + part}><div className="rw-wrap">
      {part === 'colleges' ? <Colleges {...shared} report={report} seats={seats} branches={(result.selected_branches || []).map(b => branchInfo(b).short)}/> : part === 'list' ? <MyList {...shared} rows={rows}/> : <Compare {...shared} seats={compared} listed={rows.length}/>}
      <p className="rw-legal">Based on past closing ranks. KEA and COMEDK decide the final seats, so check their official lists. <Link to="/legal/disclaimer">Disclaimer</Link></p>
    </div></main>

    {toast && <div className="rw-toast" role="status"><span>{toast.text}</span>{toast.undo && <button type="button" onClick={() => { toast.undo(); setToast(null) }}>Undo</button>}</div>}
    {openSeat && <Sheet title={openSeat.college} onClose={() => setOpenId(null)}>
      <SeatDetail seat={openSeat} rank={report.rank} choice={order.indexOf(openSeat.id) + 1} add={add} remove={remove}/></Sheet>}
  </div>
}
