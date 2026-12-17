import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react'
import {Link, useLocation, useNavigate, useSearchParams} from 'react-router-dom'
import {
  Activity, AlertTriangle, ArrowRight, ArrowUpRight, Ban, BookOpen, Check, ChevronLeft, ChevronRight, CircleDot,
  Clock, Copy, CreditCard, Database, Download, FileText, Gauge, GraduationCap, HeartPulse, IndianRupee, LayoutDashboard,
  LockKeyhole, LogOut, Mail, Menu, MessageSquare, Pause, Play, Plus, RefreshCcw, Search, Server, Shield,
  MousePointerClick, ShieldCheck, UserCog, Users, Wallet, X, Zap,
} from 'lucide-react'
import {Brand, Button, Field, Loader, Modal, notify} from '../components/UI'
import {BrandLoader, CountUp} from '../components/Motion'
import {api, formatDate, rupees} from '../lib/api'
import AdminDataIntegrity from './AdminDataIntegrity'
import AdminAdmissionIntelligence from './AdminAdmissionIntelligence'
import Payments from '../features/admin/Payments'
import Pricing from '../features/admin/Pricing'
import Team from '../features/admin/Team'
import CareerClicks from '../features/admin/CareerClicks'
import {useStaff} from '../features/admin/staff'
import {Drawer, Facts, Section, StatusPill, copyText, dateTime, humanEvent, timeAgo} from '../features/admin/kit'
import '../features/admin/console.css'

/* ---------- helpers ---------- */

const CATEGORY_META = {
  http: {label: 'Requests', icon: Server},
  auth: {label: 'Sign-ins', icon: LockKeyhole},
  prediction: {label: 'Predictions', icon: GraduationCap},
  payment: {label: 'Payments', icon: CreditCard},
  report: {label: 'Reports', icon: FileText},
  email: {label: 'Emails', icon: Mail},
  assistant: {label: 'Chatbot', icon: MessageSquare},
  career: {label: 'Jobs feed', icon: Zap},
  outbound: {label: 'Career clicks', icon: MousePointerClick},
  admin: {label: 'Admin actions', icon: Shield},
  system: {label: 'System', icon: HeartPulse},
}
const WINDOWS = [['1h', 'Last hour'], ['24h', 'Last 24 hours'], ['7d', 'Last 7 days'], ['30d', 'Last 30 days'], ['90d', 'Last 90 days']]

const clockTime = iso => iso ? new Date(iso).toLocaleTimeString('en-IN', {hour: '2-digit', minute: '2-digit', second: '2-digit'}) : '—'
function CategoryBadge({category}) {
  const meta = CATEGORY_META[category] || CATEGORY_META.system
  const Icon = meta.icon
  return <span className={'ac-cat ac-cat-' + category}><Icon size={12}/>{meta.label}</span>
}
const LevelDot = ({level}) => <span className={'ac-level ac-level-' + level} title={level}/>
function useHotkey(key, handler) {
  useEffect(() => {
    const fn = e => {
      if (e.target.closest?.('input,textarea,select')) return
      if (e.key === key && !e.metaKey && !e.ctrlKey) { e.preventDefault(); handler() }
    }
    window.addEventListener('keydown', fn)
    return () => window.removeEventListener('keydown', fn)
  }, [key, handler])
}

/* ---------- sign in ---------- */

export function AdminLogin() {
  const navigate = useNavigate(), {user} = useStaff(), {state} = useLocation()
  const [email, setEmail] = useState(''), [password, setPassword] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState('')
  useEffect(() => { if (user) navigate('/admin', {replace: true}) }, [user, navigate])
  const login = async e => {
    e.preventDefault(); setBusy(true); setError('')
    try { await api('/auth/admin/login', {method: 'POST', body: {email, password}}); notify.success('Welcome back'); navigate('/admin', {replace: true}) }
    catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  return <div className="ac-login">
    <aside className="ac-login-side">
      <Brand/>
      <div>
        <span className="ac-login-kicker">Operations console</span>
        <h2>Every request, payment and email in one place.</h2>
        <ul>
          <li><Activity size={16}/> Live activity log with full request details</li>
          <li><Wallet size={16}/> Payments, reports and student history</li>
          <li><ShieldCheck size={16}/> Reviewed admission data before publishing</li>
        </ul>
      </div>
      <small>Restricted to authorised Namma College staff. Every sign-in is logged.</small>
    </aside>
    <main className="ac-login-main">
      <form className="ac-login-card" onSubmit={login}>
        <span className="ac-login-icon"><LockKeyhole size={20}/></span>
        <h1>Sign in to the console</h1>
        <p>Use your staff email and password.</p>
        {!error && state?.expired && <div className="ac-alert" role="status">You were signed out because of inactivity, or from another device. Sign in again.</div>}
        {error && <div className="ac-alert" role="alert"><AlertTriangle size={16}/>{error}</div>}
        <Field label="Staff email"><input required autoFocus className="input" type="email" autoComplete="username" value={email} onChange={e => setEmail(e.target.value)} placeholder="admin@eduguide.in"/></Field>
        <Field label="Password"><input required type="password" autoComplete="current-password" className="input" value={password} onChange={e => setPassword(e.target.value)} placeholder="••••••••••"/></Field>
        <Button loading={busy} type="submit" className="w-full">Sign in <ArrowRight size={16}/></Button>
        <Link to="/" className="ac-login-back"><ChevronLeft size={15}/> Back to Namma College</Link>
      </form>
    </main>
  </div>
}

/* ---------- console shell ---------- */

const NAV = [
  ['Monitor', [['overview', 'Overview', LayoutDashboard], ['logs', 'Activity logs', Activity, 'logs'], ['system', 'System health', Gauge, 'system']]],
  ['Business', [['payments', 'Payments', Wallet, 'payments'], ['pricing', 'Pricing', IndianRupee, 'pricing'], ['students', 'Students', Users, 'students'], ['clicks', 'Career clicks', MousePointerClick, 'students']]],
  ['Data', [['imports', 'Cutoff datasets', Database, 'data'], ['admission', 'Admission intelligence', ShieldCheck, 'data'], ['research', 'Career research', BookOpen, 'research']]],
  ['Access', [['team', 'Team and roles', UserCog, 'super']]],
]
const ROLE_NAME = {super_admin: 'Super admin', admin: 'Admin', data_admin: 'Data admin'}

export default function Admin() {
  const {user, logout, loading, expired} = useStaff(), navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [menu, setMenu] = useState(false)
  const isStaff = Boolean(user)
  const isSuper = user?.role === 'super_admin'
  // The server checks every request too; this only hides what would be refused.
  const can = need => !need || isSuper || (user?.permissions || []).includes(need)
  const items = NAV.flatMap(([, list]) => list).filter(i => can(i[3]))
  const active = items.some(i => i[0] === params.get('tab')) ? params.get('tab') : 'overview'
  const go = useCallback(tab => { setParams(tab === 'overview' ? {} : {tab}); setMenu(false) }, [setParams])

  useEffect(() => { if (!loading && !isStaff) navigate('/admin/login', {replace: true, state: {expired}}) }, [loading, isStaff, expired, navigate])
  if (loading) return <div className="ac-boot"><BrandLoader/><span>Opening console</span></div>
  if (!isStaff) return null
  const current = items.find(i => i[0] === active)

  return <div className="ac-app">
    <aside className={'ac-sidebar' + (menu ? ' open' : '')}>
      <div className="ac-sidebar-top"><Brand/><button className="ac-icon-btn ac-only-mobile" onClick={() => setMenu(false)} aria-label="Close menu"><X size={18}/></button></div>
      <nav>
        {NAV.filter(([, list]) => list.some(i => can(i[3]))).map(([group, list]) => <div className="ac-nav-group" key={group}>
          <span>{group}</span>
          {list.filter(i => can(i[3])).map(([id, label, Icon]) =>
            <button key={id} className={active === id ? 'active' : ''} onClick={() => go(id)} aria-current={active === id ? 'page' : undefined}>
              <Icon size={17}/><span>{label}</span>
            </button>)}
        </div>)}
      </nav>
      <div className="ac-me">
        <span className="ac-avatar">{user.email[0].toUpperCase()}</span>
        <div><b>{user.name || ROLE_NAME[user.role]}</b><small title={user.email}>{user.email}</small></div>
      </div>
    </aside>
    {menu && <div className="ac-scrim" onClick={() => setMenu(false)}/>}
    <div className="ac-main">
      <header className="ac-topbar">
        <button className="ac-icon-btn ac-only-mobile" onClick={() => setMenu(true)} aria-label="Open menu"><Menu size={18}/></button>
        <div className="ac-crumbs"><span>Console</span><ChevronRight size={14}/><b>{current?.[1]}</b></div>
        <div className="ac-topbar-right">
          {can('logs') && <button className="ac-search-trigger" onClick={() => go('logs')}><Search size={15}/><span>Search logs</span><kbd>/</kbd></button>}
          <span className="ac-live"><span/>Live</span>
          <a className="ac-icon-btn" href="/" target="_blank" rel="noreferrer" title="Open site" aria-label="Open site"><ArrowUpRight size={16}/></a>
          <button type="button" className="ac-signout" onClick={logout}><LogOut size={15} aria-hidden="true"/>Sign out</button>
        </div>
      </header>
      <main className="ac-content" key={active}>
        {active === 'overview' && <Overview canLogs={can('logs')} go={go}/>}
        {active === 'logs' && <LogExplorer/>}
        {active === 'system' && <SystemHealth/>}
        {active === 'students' && <Students/>}
        {active === 'payments' && <Payments/>}
        {active === 'pricing' && <Pricing/>}
        {active === 'clicks' && <CareerClicks/>}
        {active === 'team' && <Team/>}
        {active === 'imports' && <Section title="Cutoff datasets" lead="Upload, validate, review and publish official cutoff files."><AdminDataIntegrity user={user}/></Section>}
        {active === 'admission' && <Section title="Admission intelligence" lead="Reviewed admission evidence used by College Intelligence."><AdminAdmissionIntelligence/></Section>}
        {active === 'research' && <Research/>}
      </main>
    </div>
  </div>
}

/* ---------- overview ---------- */

function Overview({canLogs, go}) {
  const [stats, setStats] = useState(null), [summary, setSummary] = useState(null), [feed, setFeed] = useState([])
  const load = useCallback(async (silent = false) => {
    try {
      const [s, sum, f] = await Promise.all([
        api('/admin/overview', {silent}),
        canLogs ? api('/admin/logs/summary?window=24h', {silent}) : Promise.resolve(null),
        canLogs ? api('/admin/logs?window=7d&page_size=10&events_only=true', {silent}) : Promise.resolve({items: []}),
      ])
      setStats(s); setSummary(sum); setFeed((f.items || []).filter(i => i.category !== 'http').slice(0, 10))
    } catch (e) { if (!silent) notify.error(e.message) }
  }, [canLogs])
  useEffect(() => { load(); const t = setInterval(() => load(true), 15000); return () => clearInterval(t) }, [load])
  if (!stats) return <Loader label="Loading overview"/>

  const errorRate = summary?.requests ? (summary.server_errors / summary.requests) * 100 : 0
  const kpis = [
    ['Students', stats.students, Users, 'Accounts created via email sign-in'],
    ['Reports sold', stats.paid_reports, FileText, `${stats.predictions} predictions started`],
    ...(stats.revenue_inr == null ? [] : [['Revenue', stats.revenue_inr, Wallet, stats.refunded_inr ? `After ${rupees(stats.refunded_inr)} refunded` : 'Before fees and taxes', v => rupees(Math.round(v))]]),
    ['Report price', stats.price_inr, IndianRupee, 'What students pay now', v => rupees(Math.round(v))],
    ...(summary ? [
      ['Requests · 24h', summary.requests, Server, `${summary.unique_visitors} visitors · ${summary.signed_in_users} signed in`],
      ['Error rate · 24h', errorRate, AlertTriangle, `${summary.server_errors} server · ${summary.client_errors} client errors`, v => v.toFixed(2) + '%'],
      ['p95 response', summary.p95_ms || 0, Gauge, `median ${summary.p50_ms ?? '—'} ms`, v => Math.round(v) + ' ms'],
    ] : []),
  ]
  return <>
    <div className="ac-page-head">
      <div><h1>Good {new Date().getHours() < 12 ? 'morning' : new Date().getHours() < 17 ? 'afternoon' : 'evening'}.</h1>
        <p>Here's what's happening on Namma College right now.</p></div>
      {canLogs && <div className="ac-page-actions"><Button variant="secondary" icon={Activity} onClick={() => go('logs')}>Open activity logs</Button></div>}
    </div>
    <div className="ac-kpis">
      {kpis.map(([label, value, Icon, hint, format]) => <div className="ac-kpi ac-reveal" key={label}>
        <div className="ac-kpi-top"><span>{label}</span><Icon size={16}/></div>
        <strong><CountUp value={value} format={format}/></strong>
        <small>{hint}</small>
      </div>)}
    </div>
    {summary && <div className="ac-grid-2">
      <section className="ac-card ac-reveal">
        <div className="ac-card-head"><div><h3>Traffic, last 24 hours</h3><p>Requests per hour. Solid black marks server errors</p></div></div>
        <TrafficChart timeline={summary.timeline}/>
      </section>
      <section className="ac-card ac-reveal">
        <div className="ac-card-head"><div><h3>Activity mix</h3><p>Events by area, last 24 hours</p></div></div>
        <CategoryBars data={summary.by_category} onPick={() => go('logs')}/>
      </section>
    </div>}
    <div className="ac-grid-2">
      {canLogs && <section className="ac-card ac-reveal">
        <div className="ac-card-head"><div><h3>Live activity</h3><p>Latest sign-ins, payments, reports and emails</p></div>
          <button className="ac-link" onClick={() => go('logs')}>All logs <ArrowRight size={14}/></button></div>
        <ul className="ac-feed">
          {feed.length ? feed.map(item => <li key={item.id}>
            <LevelDot level={item.level}/>
            <div><b>{item.message || humanEvent(item.event)}</b><small>{CATEGORY_META[item.category]?.label} · {item.actor_email || 'anonymous'}</small></div>
            <time title={dateTime(item.created_at)}>{timeAgo(item.created_at)}</time>
          </li>) : <li className="ac-empty-inline">No activity yet. It appears here as people use the site.</li>}
        </ul>
      </section>}
      {summary && <section className="ac-card ac-reveal">
        <div className="ac-card-head"><div><h3>Busiest endpoints</h3><p>Count, failures and average time</p></div></div>
        <table className="ac-table compact"><thead><tr><th>Endpoint</th><th className="num">Calls</th><th className="num">Failed</th><th className="num">Avg</th></tr></thead>
          <tbody>{summary.top_paths.map(p => <tr key={p.path}><td className="mono ac-ellipsis" title={p.path}>{p.path.replace('/api/v1', '')}</td><td className="num">{p.count}</td><td className={'num' + (p.errors ? ' ac-err-text' : '')}>{p.errors}</td><td className="num">{p.avg_ms} ms</td></tr>)}</tbody></table>
        {!summary.top_paths.length && <div className="ac-empty-inline">No requests in this window.</div>}
        {summary.top_errors.length > 0 && <>
          <h4 className="ac-subhead">Recent errors</h4>
          <ul className="ac-error-list">{summary.top_errors.map(e => <li key={e.event + e.category}><AlertTriangle size={14}/><span>{humanEvent(e.event)}</span><small>{e.count}× · {timeAgo(e.last_seen)}</small></li>)}</ul>
        </>}
      </section>}
    </div>
  </>
}

function TrafficChart({timeline}) {
  const max = Math.max(1, ...timeline.map(t => t.requests))
  const [hover, setHover] = useState(null)
  return <div className="ac-chart" onMouseLeave={() => setHover(null)}>
    <div className="ac-chart-bars">
      {timeline.map((t, i) => <div className="ac-chart-col" key={t.start} onMouseEnter={() => setHover(i)}>
        <div className="ac-bar" style={{'--h': `${(t.requests / max) * 100}%`, '--d': `${i * 18}ms`}}>
          {t.errors > 0 && <div className="ac-bar-err" style={{height: `${Math.max(6, (t.errors / Math.max(1, t.requests)) * 100)}%`}}/>}
        </div>
      </div>)}
    </div>
    <div className="ac-chart-axis"><span>{clockTime(timeline[0]?.start).slice(0, 5)}</span><span>{clockTime(timeline[12]?.start).slice(0, 5)}</span><span>now</span></div>
    {hover !== null && <div className="ac-chart-tip" style={{left: `${(hover / 24) * 100}%`}}>
      <b>{timeline[hover].requests} requests</b><span>{timeline[hover].errors} errors · from {clockTime(timeline[hover].start).slice(0, 5)}</span>
    </div>}
  </div>
}

function CategoryBars({data, onPick}) {
  const rows = Object.entries(data || {}).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1])
  const max = Math.max(1, ...rows.map(r => r[1]))
  if (!rows.length) return <div className="ac-empty-inline">No events in this window.</div>
  return <ul className="ac-catbars">{rows.map(([cat, n]) => <li key={cat} onClick={onPick}>
    <CategoryBadge category={cat}/><div className="ac-catbar"><span style={{'--w': `${(n / max) * 100}%`}}/></div><b>{n.toLocaleString('en-IN')}</b>
  </li>)}</ul>
}

/* ---------- activity logs ---------- */

function LogExplorer() {
  const [filters, setFilters] = useState({window: '24h', category: '', level: '', status: '', q: ''})
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState(null), [summary, setSummary] = useState(null)
  const [live, setLive] = useState(false), [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState(null)
  const searchRef = useRef()
  useHotkey('/', () => searchRef.current?.focus())

  const qs = useMemo(() => {
    const p = new URLSearchParams({page, page_size: 50})
    Object.entries(filters).forEach(([k, v]) => v && p.set(k, v))
    return p.toString()
  }, [filters, page])

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      const [list, sum] = await Promise.all([api('/admin/logs?' + qs, {silent}), api('/admin/logs/summary?window=' + filters.window, {silent})])
      setData(list); setSummary(sum)
    } catch (e) { if (!silent) notify.error(e.message) } finally { setLoading(false) }
  }, [qs, filters.window])
  useEffect(() => { load() }, [load])
  useEffect(() => { if (!live) return; const t = setInterval(() => load(true), 4000); return () => clearInterval(t) }, [live, load])
  useEffect(() => { const t = setTimeout(() => { setFilters(f => ({...f, q: query.trim()})); setPage(1) }, 300); return () => clearTimeout(t) }, [query])

  const set = (key, value) => { setFilters(f => ({...f, [key]: f[key] === value ? '' : value})); setPage(1) }
  const exportCsv = () => {
    const p = new URLSearchParams(); Object.entries(filters).forEach(([k, v]) => v && p.set(k, v))
    window.location.href = '/api/v1/admin/logs/export?' + p.toString()
  }
  const levels = summary?.by_level || {}

  return <>
    <div className="ac-page-head">
      <div><h1>Activity logs</h1><p>Every API request and platform event, with who, when, from which device and where.</p></div>
      <div className="ac-page-actions">
        <button className={'ac-toggle' + (live ? ' on' : '')} onClick={() => setLive(v => !v)} aria-pressed={live}>
          {live ? <Pause size={14}/> : <Play size={14}/>}{live ? 'Live tail on' : 'Live tail'}
        </button>
        <Button variant="secondary" icon={Download} onClick={exportCsv}>Export CSV</Button>
        <button className="ac-icon-btn" title="Refresh" onClick={() => load()}><RefreshCcw size={16} className={loading ? 'spin' : ''}/></button>
      </div>
    </div>

    <div className="ac-filters">
      <div className="ac-search"><Search size={15}/><input ref={searchRef} value={query} onChange={e => setQuery(e.target.value)} placeholder="Email, event, path, IP, city or device" aria-label="Search logs"/>{query ? <button onClick={() => setQuery('')} aria-label="Clear"><X size={14}/></button> : <kbd>/</kbd>}</div>
      <select className="ac-select" value={filters.window} onChange={e => { setFilters(f => ({...f, window: e.target.value})); setPage(1) }} aria-label="Time range">
        {WINDOWS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
      <div className="ac-seg" role="group" aria-label="Level">
        {[['', 'All'], ['info', `Info ${levels.info ?? ''}`], ['warning', `Warnings ${levels.warning ?? ''}`], ['error', `Errors ${levels.error ?? ''}`]].map(([v, l]) =>
          <button key={v || 'all'} className={(filters.level === v ? 'on ' : '') + (v ? 'lv-' + v : '')} onClick={() => { setFilters(f => ({...f, level: v})); setPage(1) }}>{l}</button>)}
      </div>
      {filters.category === 'http' && <div className="ac-seg" role="group" aria-label="Status">
        {[['2xx', '2xx'], ['4xx', '4xx'], ['5xx', '5xx']].map(([v, l]) => <button key={v} className={filters.status === v ? 'on' : ''} onClick={() => set('status', v)}>{l}</button>)}
      </div>}
    </div>
    <div className="ac-chips" role="group" aria-label="Category">
      {Object.entries(CATEGORY_META).map(([cat, meta]) => {
        const Icon = meta.icon
        return <button key={cat} className={'ac-chip' + (filters.category === cat ? ' on' : '')} onClick={() => { set('category', cat); if (cat !== 'http') setFilters(f => ({...f, status: ''})) }}>
          <Icon size={13}/>{meta.label}<span>{summary?.by_category?.[cat] ?? 0}</span>
        </button>
      })}
    </div>

    <section className="ac-card ac-card-flush">
      {!data ? <div className="ac-pad"><Loader label="Loading logs"/></div> : <>
        <div className="ac-table-wrap">
          <table className="ac-table ac-logs">
            <thead><tr><th style={{width: 120}}>Time</th><th style={{width: 130}}>Area</th><th>Event</th><th>Who</th><th>Device and location</th><th className="num" style={{width: 110}}>Result</th></tr></thead>
            <tbody>
              {data.items.map(item => <tr key={item.id} className={'lv-row-' + item.level + (selected === item.id ? ' selected' : '')} onClick={() => setSelected(item.id)} tabIndex={0} onKeyDown={e => e.key === 'Enter' && setSelected(item.id)}>
                <td><span className="ac-time" title={dateTime(item.created_at)}>{clockTime(item.created_at)}</span><small>{timeAgo(item.created_at)}</small></td>
                <td><CategoryBadge category={item.category}/></td>
                <td className="ac-event"><LevelDot level={item.level}/><div><b>{item.category === 'http' ? <span className="mono">{item.method} {item.path?.replace('/api/v1', '')}</span> : (item.message || humanEvent(item.event))}</b>
                  <small>{[item.category !== 'http' && humanEvent(item.event), item.resource].filter(Boolean).join(' · ')}</small></div></td>
                <td className="ac-who">{item.actor_email ? <><b>{item.actor_email}</b><small>{ROLE_NAME[item.actor_role] || item.actor_role || ''}</small></> : <span className="ac-muted">Not signed in</span>}</td>
                <td className="ac-from">{item.device || '—'}<small>{[item.location, item.ip].filter(Boolean).join(' · ')}</small></td>
                <td className="num">{item.status_code ? <span className={'ac-code c' + String(item.status_code)[0]}>{item.status_code}</span> : null}{item.duration_ms != null && <small className="ac-ms">{item.duration_ms} ms</small>}</td>
              </tr>)}
            </tbody>
          </table>
          {!data.items.length && <div className="ac-empty"><Activity size={22}/><b>No matching activity</b><span>Try a wider time range or clear the filters.</span></div>}
        </div>
        <div className="ac-pager">
          <span>{data.total.toLocaleString('en-IN')} entries · page {data.page} of {data.pages}</span>
          <div><button className="ac-icon-btn" disabled={page <= 1} onClick={() => setPage(p => p - 1)} aria-label="Previous page"><ChevronLeft size={16}/></button>
            <button className="ac-icon-btn" disabled={page >= data.pages} onClick={() => setPage(p => p + 1)} aria-label="Next page"><ChevronRight size={16}/></button></div>
        </div>
      </>}
    </section>
    {selected && <LogDrawer id={selected} onClose={() => setSelected(null)} onPick={setSelected}/>}
  </>
}

function LogDrawer({id, onClose, onPick}) {
  const [entry, setEntry] = useState(null)
  useEffect(() => { setEntry(null); api('/admin/logs/' + id, {silent: true}).then(setEntry).catch(e => { notify.error(e.message); onClose() }) }, [id, onClose])
  useEffect(() => { const fn = e => e.key === 'Escape' && onClose(); window.addEventListener('keydown', fn); return () => window.removeEventListener('keydown', fn) }, [onClose])
  const fields = entry ? [
    ['When', dateTime(entry.created_at)], ['Level', entry.level], ['Area', CATEGORY_META[entry.category]?.label],
    ['Event', humanEvent(entry.event)], ['User', entry.actor_email], ['Role', entry.actor_role], ['User ID', entry.actor_id],
    ['Device', entry.device], ['Location', entry.location], ['IP address', entry.ip], ['Request', entry.method && `${entry.method} ${entry.path}`], ['Status', entry.status_code],
    ['Duration', entry.duration_ms != null && `${entry.duration_ms} ms`], ['Resource', entry.resource],
    ['Request ID', entry.request_id], ['Browser string', entry.user_agent],
  ].filter(([, v]) => v !== null && v !== undefined && v !== '' && v !== false) : []
  return <div className="ac-drawer-wrap" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <aside className="ac-drawer" role="dialog" aria-modal="true" aria-label="Log entry">
      <header><div>{entry && <CategoryBadge category={entry.category}/>}<h2>{entry ? (entry.message || humanEvent(entry.event)) : 'Loading…'}</h2></div>
        <button className="ac-icon-btn" onClick={onClose} aria-label="Close"><X size={18}/></button></header>
      {!entry ? <div className="ac-pad"><Loader label="Loading entry"/></div> : <div className="ac-drawer-body">
        <dl className="ac-dl">{fields.map(([k, v]) => <React.Fragment key={k}><dt>{k}</dt><dd className={['Request ID', 'User ID', 'Request', 'IP address'].includes(k) ? 'mono' : ''}>{String(v)}</dd></React.Fragment>)}</dl>
        <div className="ac-json-head"><h4>Details</h4><button className="ac-link" onClick={() => copyText(JSON.stringify(entry, null, 2))}><Copy size={13}/> Copy entry</button></div>
        <pre className="ac-json">{JSON.stringify(entry.details || {}, null, 2)}</pre>
        {entry.related?.length > 0 && <>
          <h4 className="ac-subhead">Same request ({entry.related.length})</h4>
          <ul className="ac-related">{entry.related.map(r => <li key={r.id} onClick={() => onPick(r.id)}><LevelDot level={r.level}/><span>{r.message || humanEvent(r.event)}</span><CategoryBadge category={r.category}/></li>)}</ul>
        </>}
      </div>}
    </aside>
  </div>
}

/* ---------- system health ---------- */

function SystemHealth() {
  const [data, setData] = useState(null)
  useEffect(() => { api('/admin/system').then(setData).catch(e => notify.error(e.message)) }, [])
  if (!data) return <Loader label="Checking services"/>
  const cards = [
    [Mail, 'Email', data.email.mode === 'brevo' ? 'Sending via Brevo' : 'Simulated (not sent)', data.email.mode === 'brevo', `Sender ${data.email.sender} · last activity ${timeAgo(data.email.last_activity)}`],
    [CreditCard, 'Payments', data.payments.mode.startsWith('cashfree') ? data.payments.mode : 'Simulated checkout', data.payments.mode.startsWith('cashfree'), `Report price ${rupees(data.payments.price_inr)}`],
    [Database, 'Database', data.database, data.database !== 'sqlite', data.database === 'sqlite' ? 'Local file database. Use Supabase/PostgreSQL in production.' : 'Managed PostgreSQL'],
    [Server, 'Cache & locks', data.redis === 'redis' ? 'Redis' : 'In-memory', data.redis === 'redis', data.redis === 'redis' ? 'Shared across workers' : 'Single process only. Configure REDIS_URL for production.'],
    [FileText, 'Report storage', data.storage.r2_configured ? 'Cloudflare R2' : 'Generated on demand', data.storage.r2_configured, data.storage.r2_configured ? 'PDFs archived privately' : 'Set R2_* to archive PDFs'],
    [MessageSquare, 'Chat assistant', data.assistant.provider, data.assistant.provider !== 'offline', data.assistant.provider === 'claude' ? 'Claude API' : data.assistant.provider === 'qwen' ? 'Local Qwen via Ollama' : 'Built-in answers only'],
    [Zap, 'Jobs feed', data.career.live ? 'Collecting' : 'Off', !!data.career.last_collection, data.career.last_collection ? `Last run ${timeAgo(data.career.last_collection)}` : 'No collection recorded yet'],
    [AlertTriangle, 'Errors · 24h', String(data.errors_24h), data.errors_24h === 0, `Logs kept ${data.log_retention_days} days`],
  ]
  return <Section title="System health" lead={`Environment: ${data.environment}. What's configured, and whether it's working.`}>
    <div className="ac-health">
      {cards.map(([Icon, title, value, ok, hint]) => <div className="ac-health-card ac-reveal" key={title}>
        <div className="ac-health-top"><span className="ac-health-icon"><Icon size={17}/></span><span className={'ac-health-state ' + (ok ? 'ok' : 'warn')}>{ok ? <Check size={12}/> : <CircleDot size={12}/>}{ok ? 'Ready' : 'Check'}</span></div>
        <b>{title}</b><strong>{value}</strong><small>{hint}</small>
      </div>)}
    </div>
  </Section>
}

/* ---------- students ---------- */

function Students() {
  const [rows, setRows] = useState(null), [q, setQ] = useState(''), [sort, setSort] = useState('joined'), [open, setOpen] = useState(null)
  const load = useCallback(() => api('/admin/students').then(setRows).catch(e => notify.error(e.message)), [])
  useEffect(() => { load() }, [load])
  const shown = useMemo(() => (rows || []).filter(r => r.email.toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => sort === 'email' ? a.email.localeCompare(b.email) : sort === 'spent' ? b.spent_inr - a.spent_inr : new Date(b[sort]) - new Date(a[sort])), [rows, q, sort])
  return <Section title="Students" lead="Accounts are created when a student verifies their email.">
    <div className="ac-filters">
      <div className="ac-search"><Search size={15}/><input value={q} onChange={e => setQ(e.target.value)} placeholder="Search by email" aria-label="Search students"/></div>
      <select className="ac-select" value={sort} onChange={e => setSort(e.target.value)} aria-label="Sort"><option value="joined">Newest first</option><option value="last_active">Recently active</option><option value="spent">Highest spend</option><option value="email">Email A–Z</option></select>
    </div>
    <section className="ac-card ac-card-flush">
      {!rows ? <div className="ac-pad"><Loader label="Loading students"/></div> : <div className="ac-table-wrap"><table className="ac-table">
        <thead><tr><th>Student</th><th>Joined</th><th>Last active</th><th className="num">Predictions</th><th className="num">Paid</th><th className="num">Spent</th></tr></thead>
        <tbody>{shown.map(s => <tr key={s.id} onClick={() => setOpen(s.id)} tabIndex={0} onKeyDown={e => e.key === 'Enter' && setOpen(s.id)}>
          <td><div className="ac-person"><span className="ac-avatar sm">{s.email[0].toUpperCase()}</span><b>{s.email}</b>{s.is_active === false && <StatusPill status="Blocked"/>}</div></td>
          <td>{formatDate(s.joined)}</td><td>{timeAgo(s.last_active)}</td><td className="num">{s.predictions}</td><td className="num">{s.paid_reports}</td><td className="num">{rupees(s.spent_inr)}</td>
        </tr>)}</tbody></table>
        {!shown.length && <div className="ac-empty"><Users size={22}/><b>No students found</b></div>}
      </div>}
    </section>
    {open && <StudentDrawer id={open} onChanged={load} onClose={() => setOpen(null)}/>}
  </Section>
}

function StudentDrawer({id, onChanged, onClose}) {
  const [s, setS] = useState(null), [busy, setBusy] = useState(false), [confirm, setConfirm] = useState(false)
  useEffect(() => { let on = true; api('/admin/students/' + id).then(r => on && setS(r)).catch(e => { notify.error(e.message); onClose() }); return () => { on = false } }, [id])
  const setActive = async active => {
    setBusy(true)
    try {
      await api(`/admin/students/${id}/status`, {method: 'PUT', body: {is_active: active}})
      setS(old => ({...old, is_active: active})); setConfirm(false); onChanged()
      notify.success(active ? 'Student unblocked' : 'Student blocked and signed out')
    } catch (e) { notify.error(e.message) } finally { setBusy(false) }
  }
  const signOut = async () => {
    setBusy(true)
    try { const r = await api(`/admin/students/${id}/sign-out`, {method: 'POST', body: {}}); notify.success(r.signed_out ? `Signed out of ${r.signed_out} device${r.signed_out === 1 ? '' : 's'}` : 'Not signed in anywhere') }
    catch (e) { notify.error(e.message) } finally { setBusy(false) }
  }
  return <Drawer label="Student" title={s?.email || 'Loading…'} badge={s && <StatusPill status={s.is_active ? 'Active' : 'Blocked'}/>} onClose={onClose}>
      {!s ? <div className="ac-pad"><Loader label="Loading student"/></div> : <div className="ac-drawer-body">
        <div className="ac-drawer-acts">
          {s.is_active ? <Button icon={Ban} onClick={() => setConfirm(true)}>Block student</Button> : <Button icon={Check} loading={busy} onClick={() => setActive(true)}>Unblock student</Button>}
          {s.is_active && <Button variant="secondary" icon={LogOut} loading={busy} onClick={signOut}>Sign out everywhere</Button>}</div>
        <Facts mono={['Student ID']} rows={[['Joined', dateTime(s.joined)], ['Student ID', s.id]]}/>
        <h4 className="ac-subhead">Predictions ({s.predictions.length})</h4>
        <ul className="ac-related">{s.predictions.map(p => <li key={p.id}><GraduationCap size={14}/><span>{p.exam} · rank {Number(p.rank).toLocaleString('en-IN')} · {p.category} · R{p.round}{p.location && p.location !== 'Any' ? ' · ' + p.location : ''}</span><StatusPill status={p.status}/></li>)}
          {!s.predictions.length && <li className="ac-muted">None yet</li>}</ul>
        <h4 className="ac-subhead">Payments ({s.payments.length})</h4>
        <ul className="ac-related">{s.payments.map(p => <li key={p.order_id}><CreditCard size={14}/><span className="mono">{p.order_id}</span><b>{rupees(p.amount_inr)}</b><StatusPill status={p.status}/></li>)}
          {!s.payments.length && <li className="ac-muted">None yet</li>}</ul>
        <h4 className="ac-subhead">Recent activity</h4>
        <ul className="ac-feed tight">{s.activity.map(a => <li key={a.id}><LevelDot level={a.level}/><div><b>{a.message || humanEvent(a.event)}</b><small>{CATEGORY_META[a.category]?.label}</small></div><time>{timeAgo(a.created_at)}</time></li>)}
          {!s.activity.length && <li className="ac-empty-inline">No recorded activity yet.</li>}</ul>
      </div>}
      <Modal open={confirm} onClose={() => setConfirm(false)} title="Block student"><div className="ac-modal-form"><h2>Block this student?</h2><p>{s?.email} is signed out at once and can't sign in, buy or open reports until you unblock them. Their reports are kept. If they are also on your team, that access is separate and stays on.</p>
        <div className="ac-modal-acts"><Button variant="secondary" onClick={() => setConfirm(false)}>Cancel</Button><Button loading={busy} onClick={() => setActive(false)}>Block student</Button></div></div></Modal>
  </Drawer>
}

/* ---------- career research ---------- */

function Research() {
  const [items, setItems] = useState(null), [open, setOpen] = useState(false), [busy, setBusy] = useState(false)
  const [form, setForm] = useState({technology: '', summary: '', branches: 'ECE', source_url: '', evidence_date: ''})
  const load = () => api('/admin/trends').then(setItems).catch(e => notify.error(e.message))
  useEffect(() => { load() }, [])
  const save = async e => {
    e.preventDefault(); setBusy(true)
    try { await api('/admin/trends', {method: 'POST', body: {...form, branches: form.branches.split(',').map(x => x.trim().toUpperCase()).filter(Boolean)}}); notify.success('Draft created'); setOpen(false); load() }
    catch (err) { notify.error(err.message) } finally { setBusy(false) }
  }
  const publish = async id => {
    if (!window.confirm('Publish this research to students?')) return
    try { await api('/admin/trends/' + id + '/publish', {method: 'POST', body: {}}); notify.success('Published'); load() } catch (e) { notify.error(e.message) }
  }
  return <Section title="Career research" lead="Technology → careers → branches. Only reviewed evidence reaches students." actions={<Button icon={Plus} onClick={() => setOpen(true)}>Add research</Button>}>
    <section className="ac-card ac-card-flush">
      {!items ? <div className="ac-pad"><Loader label="Loading research"/></div> : <ul className="ac-research">{items.map(t => <li key={t.id}>
        <div><div className="ac-research-title"><b>{t.technology}</b><StatusPill status={t.status}/>{t.is_demo && <span className="ac-pill ac-pill-warn">demo</span>}</div>
          <p>{t.summary}</p>
          <div className="ac-tags">{(t.branches || []).map(b => <span key={b}>{b}</span>)}<small>{t.evidence_date}{!t.is_demo && t.source_url && <> · <a href={t.source_url} target="_blank" rel="noreferrer">source</a></>}</small></div></div>
        {t.status === 'draft' && <Button variant="secondary" onClick={() => publish(t.id)}>Publish</Button>}
      </li>)}{!items.length && <li className="ac-empty"><BookOpen size={22}/><b>No research yet</b></li>}</ul>}
    </section>
    <Modal open={open} onClose={() => setOpen(false)} title="Add career research"><form className="ac-modal-form" onSubmit={save}>
      <h2>Add research evidence</h2><p>Saved as a draft for review.</p>
      {[['technology', 'Technology'], ['summary', 'Summary'], ['branches', 'Branch codes (comma-separated)'], ['source_url', 'Source URL'], ['evidence_date', 'Publication date (YYYY-MM-DD)']].map(([key, label]) =>
        <Field key={key} label={label}><input required className="input" type={key === 'source_url' ? 'url' : 'text'} value={form[key]} onChange={e => setForm({...form, [key]: e.target.value})}/></Field>)}
      <Button loading={busy} className="w-full" type="submit">Create draft</Button>
    </form></Modal>
  </Section>
}
