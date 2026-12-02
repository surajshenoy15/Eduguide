import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react'
import {Link, useNavigate, useSearchParams} from 'react-router-dom'
import {
  Activity, AlertTriangle, ArrowRight, ArrowUpRight, BookOpen, Check, ChevronLeft, ChevronRight, CircleDot,
  Clock, Copy, CreditCard, Database, Download, FileText, Gauge, GraduationCap, HeartPulse, LayoutDashboard,
  LockKeyhole, LogOut, Mail, Menu, MessageSquare, Pause, Play, Plus, RefreshCcw, Search, Server, Shield,
  ShieldCheck, Users, Wallet, X, Zap,
} from 'lucide-react'
import {Brand, Button, Field, Loader, Modal, notify, useAuth} from '../components/UI'
import {BrandLoader, CountUp} from '../components/Motion'
import {api, formatDate, rupees} from '../lib/api'
import AdminDataIntegrity from './AdminDataIntegrity'
import AdminAdmissionIntelligence from './AdminAdmissionIntelligence'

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
  admin: {label: 'Admin actions', icon: Shield},
  system: {label: 'System', icon: HeartPulse},
}
const WINDOWS = [['1h', 'Last hour'], ['24h', 'Last 24 hours'], ['7d', 'Last 7 days'], ['30d', 'Last 30 days'], ['90d', 'Last 90 days']]

function timeAgo(iso) {
  if (!iso) return '—'
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 45) return 'just now'
  if (s < 3600) return `${Math.round(s / 60)}m ago`
  if (s < 86400) return `${Math.round(s / 3600)}h ago`
  return `${Math.round(s / 86400)}d ago`
}
const dateTime = iso => iso ? new Date(iso).toLocaleString('en-IN', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit'}) : '—'
const clockTime = iso => iso ? new Date(iso).toLocaleTimeString('en-IN', {hour: '2-digit', minute: '2-digit', second: '2-digit'}) : '—'
const humanEvent = e => String(e || '').replace(/_/g, ' ')

function CategoryBadge({category}) {
  const meta = CATEGORY_META[category] || CATEGORY_META.system
  const Icon = meta.icon
  return <span className={'ac-cat ac-cat-' + category}><Icon size={12}/>{meta.label}</span>
}
const LevelDot = ({level}) => <span className={'ac-level ac-level-' + level} title={level}/>
function StatusPill({status}) {
  const value = String(status || '').toLowerCase()
  const tone = ['paid', 'published', 'success', 'ok'].includes(value) ? 'ok' : ['failed', 'error', 'cancelled'].includes(value) ? 'err' : 'warn'
  return <span className={'ac-pill ac-pill-' + tone}>{String(status || '—').replace(/_/g, ' ')}</span>
}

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
  const navigate = useNavigate(), {user, setUser} = useAuth()
  const [email, setEmail] = useState(''), [password, setPassword] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState('')
  useEffect(() => { if (['super_admin', 'data_admin'].includes(user?.role)) navigate('/admin') }, [user, navigate])
  const login = async e => {
    e.preventDefault(); setBusy(true); setError('')
    try { const r = await api('/auth/admin/login', {method: 'POST', body: {email, password}}); setUser(r.user); notify.success('Welcome back'); navigate('/admin') }
    catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  return <div className="ac-login">
    <aside className="ac-login-side">
      <Brand/>
      <div>
        <span className="ac-login-kicker">Operations console</span>
        <h2>Every request, payment and email: visible in one place.</h2>
        <ul>
          <li><Activity size={16}/> Live activity log with full request details</li>
          <li><Wallet size={16}/> Payments, reports and student history</li>
          <li><ShieldCheck size={16}/> Reviewed admission data before publishing</li>
        </ul>
      </div>
      <small>Restricted to authorised EduGuide staff. Every sign-in is logged.</small>
    </aside>
    <main className="ac-login-main">
      <form className="ac-login-card" onSubmit={login}>
        <span className="ac-login-icon"><LockKeyhole size={20}/></span>
        <h1>Sign in to the console</h1>
        <p>Use your staff email and password.</p>
        {error && <div className="ac-alert" role="alert"><AlertTriangle size={16}/>{error}</div>}
        <Field label="Staff email"><input required autoFocus className="input" type="email" autoComplete="username" value={email} onChange={e => setEmail(e.target.value)} placeholder="admin@eduguide.in"/></Field>
        <Field label="Password"><input required type="password" autoComplete="current-password" className="input" value={password} onChange={e => setPassword(e.target.value)} placeholder="••••••••••"/></Field>
        <Button loading={busy} type="submit" className="w-full">Sign in <ArrowRight size={16}/></Button>
        <Link to="/" className="ac-login-back"><ChevronLeft size={15}/> Back to EduGuide</Link>
      </form>
    </main>
  </div>
}

/* ---------- console shell ---------- */

const NAV = [
  ['Monitor', [['overview', 'Overview', LayoutDashboard], ['logs', 'Activity logs', Activity, 'super'], ['system', 'System health', Gauge]]],
  ['People & revenue', [['students', 'Students', Users], ['payments', 'Payments', Wallet]]],
  ['Data', [['imports', 'Cutoff datasets', Database], ['admission', 'Admission intelligence', ShieldCheck], ['research', 'Career research', BookOpen]]],
]

export default function Admin() {
  const {user, logout, loading} = useAuth(), navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [menu, setMenu] = useState(false)
  const isStaff = ['super_admin', 'data_admin'].includes(user?.role)
  const isSuper = user?.role === 'super_admin'
  const items = NAV.flatMap(([, list]) => list).filter(i => i[3] !== 'super' || isSuper)
  const active = items.some(i => i[0] === params.get('tab')) ? params.get('tab') : 'overview'
  const go = useCallback(tab => { setParams(tab === 'overview' ? {} : {tab}); setMenu(false) }, [setParams])

  useEffect(() => { if (!loading && !isStaff) navigate('/admin/login') }, [loading, isStaff, navigate])
  if (loading) return <div className="ac-boot"><BrandLoader/><span>Opening console</span></div>
  if (!isStaff) return null
  const current = items.find(i => i[0] === active)

  return <div className="ac-app">
    <aside className={'ac-sidebar' + (menu ? ' open' : '')}>
      <div className="ac-sidebar-top"><Brand/><button className="ac-icon-btn ac-only-mobile" onClick={() => setMenu(false)} aria-label="Close menu"><X size={18}/></button></div>
      <nav>
        {NAV.map(([group, list]) => <div className="ac-nav-group" key={group}>
          <span>{group}</span>
          {list.filter(i => i[3] !== 'super' || isSuper).map(([id, label, Icon]) =>
            <button key={id} className={active === id ? 'active' : ''} onClick={() => go(id)} aria-current={active === id ? 'page' : undefined}>
              <Icon size={17}/><span>{label}</span>
            </button>)}
        </div>)}
      </nav>
      <div className="ac-me">
        <span className="ac-avatar">{user.email[0].toUpperCase()}</span>
        <div><b>{user.role === 'super_admin' ? 'Super admin' : 'Data admin'}</b><small title={user.email}>{user.email}</small></div>
        <button className="ac-icon-btn" title="Sign out" aria-label="Sign out" onClick={async () => { await logout(); navigate('/admin/login') }}><LogOut size={16}/></button>
      </div>
    </aside>
    {menu && <div className="ac-scrim" onClick={() => setMenu(false)}/>}
    <div className="ac-main">
      <header className="ac-topbar">
        <button className="ac-icon-btn ac-only-mobile" onClick={() => setMenu(true)} aria-label="Open menu"><Menu size={18}/></button>
        <div className="ac-crumbs"><span>Console</span><ChevronRight size={14}/><b>{current?.[1]}</b></div>
        <div className="ac-topbar-right">
          {isSuper && <button className="ac-search-trigger" onClick={() => go('logs')}><Search size={15}/><span>Search logs</span><kbd>/</kbd></button>}
          <span className="ac-live"><span/>Live</span>
          <a className="ac-icon-btn" href="/" target="_blank" rel="noreferrer" title="Open site"><ArrowUpRight size={16}/></a>
        </div>
      </header>
      <main className="ac-content" key={active}>
        {active === 'overview' && <Overview isSuper={isSuper} go={go}/>}
        {active === 'logs' && <LogExplorer/>}
        {active === 'system' && <SystemHealth/>}
        {active === 'students' && <Students/>}
        {active === 'payments' && <Payments/>}
        {active === 'imports' && <Section title="Cutoff datasets" lead="Upload, validate, review and publish official cutoff files."><AdminDataIntegrity user={user}/></Section>}
        {active === 'admission' && <Section title="Admission intelligence" lead="Reviewed admission evidence used by College Intelligence."><AdminAdmissionIntelligence/></Section>}
        {active === 'research' && <Research/>}
      </main>
    </div>
  </div>
}

function Section({title, lead, actions, children}) {
  return <>
    <div className="ac-page-head"><div><h1>{title}</h1>{lead && <p>{lead}</p>}</div>{actions && <div className="ac-page-actions">{actions}</div>}</div>
    {children}
  </>
}

/* ---------- overview ---------- */

function Overview({isSuper, go}) {
  const [stats, setStats] = useState(null), [summary, setSummary] = useState(null), [feed, setFeed] = useState([])
  const load = useCallback(async (silent = false) => {
    try {
      const [s, sum, f] = await Promise.all([
        api('/admin/overview', {silent}),
        isSuper ? api('/admin/logs/summary?window=24h', {silent}) : Promise.resolve(null),
        isSuper ? api('/admin/logs?window=7d&page_size=10&events_only=true', {silent}) : Promise.resolve({items: []}),
      ])
      setStats(s); setSummary(sum); setFeed((f.items || []).filter(i => i.category !== 'http').slice(0, 10))
    } catch (e) { if (!silent) notify.error(e.message) }
  }, [isSuper])
  useEffect(() => { load(); const t = setInterval(() => load(true), 15000); return () => clearInterval(t) }, [load])
  if (!stats) return <Loader label="Loading overview"/>

  const errorRate = summary?.requests ? (summary.server_errors / summary.requests) * 100 : 0
  const kpis = [
    ['Students', stats.students, Users, 'Accounts created via email sign-in'],
    ['Reports sold', stats.paid_reports, FileText, `${stats.predictions} predictions started`],
    ['Revenue', stats.revenue_inr, Wallet, 'Gross, before fees and taxes', v => rupees(Math.round(v))],
    ...(summary ? [
      ['Requests · 24h', summary.requests, Server, `${summary.unique_visitors} visitors · ${summary.signed_in_users} signed in`],
      ['Error rate · 24h', errorRate, AlertTriangle, `${summary.server_errors} server · ${summary.client_errors} client errors`, v => v.toFixed(2) + '%'],
      ['p95 response', summary.p95_ms || 0, Gauge, `median ${summary.p50_ms ?? '—'} ms`, v => Math.round(v) + ' ms'],
    ] : []),
  ]
  return <>
    <div className="ac-page-head">
      <div><h1>Good {new Date().getHours() < 12 ? 'morning' : new Date().getHours() < 17 ? 'afternoon' : 'evening'}.</h1>
        <p>Here's what's happening on EduGuide right now.</p></div>
      {isSuper && <div className="ac-page-actions"><Button variant="secondary" icon={Activity} onClick={() => go('logs')}>Open activity logs</Button></div>}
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
        <div className="ac-card-head"><div><h3>Traffic, last 24 hours</h3><p>API requests per hour, server errors in red</p></div></div>
        <TrafficChart timeline={summary.timeline}/>
      </section>
      <section className="ac-card ac-reveal">
        <div className="ac-card-head"><div><h3>Activity mix</h3><p>Events by area, last 24 hours</p></div></div>
        <CategoryBars data={summary.by_category} onPick={() => go('logs')}/>
      </section>
    </div>}
    <div className="ac-grid-2">
      {isSuper && <section className="ac-card ac-reveal">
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
      <div><h1>Activity logs</h1><p>Every API request and platform event, with who, when, where and how long.</p></div>
      <div className="ac-page-actions">
        <button className={'ac-toggle' + (live ? ' on' : '')} onClick={() => setLive(v => !v)} aria-pressed={live}>
          {live ? <Pause size={14}/> : <Play size={14}/>}{live ? 'Live tail on' : 'Live tail'}
        </button>
        <Button variant="secondary" icon={Download} onClick={exportCsv}>Export CSV</Button>
        <button className="ac-icon-btn" title="Refresh" onClick={() => load()}><RefreshCcw size={16} className={loading ? 'spin' : ''}/></button>
      </div>
    </div>

    <div className="ac-filters">
      <div className="ac-search"><Search size={15}/><input ref={searchRef} value={query} onChange={e => setQuery(e.target.value)} placeholder="Search events, emails, paths, IPs or request IDs" aria-label="Search logs"/>{query ? <button onClick={() => setQuery('')} aria-label="Clear"><X size={14}/></button> : <kbd>/</kbd>}</div>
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
            <thead><tr><th style={{width: 120}}>Time</th><th style={{width: 130}}>Area</th><th>Event</th><th>Who</th><th className="num" style={{width: 110}}>Result</th></tr></thead>
            <tbody>
              {data.items.map(item => <tr key={item.id} className={'lv-row-' + item.level + (selected === item.id ? ' selected' : '')} onClick={() => setSelected(item.id)} tabIndex={0} onKeyDown={e => e.key === 'Enter' && setSelected(item.id)}>
                <td><span className="ac-time" title={dateTime(item.created_at)}>{clockTime(item.created_at)}</span><small>{timeAgo(item.created_at)}</small></td>
                <td><CategoryBadge category={item.category}/></td>
                <td className="ac-event"><LevelDot level={item.level}/><div><b>{item.category === 'http' ? <span className="mono">{item.method} {item.path?.replace('/api/v1', '')}</span> : (item.message || humanEvent(item.event))}</b>
                  <small>{item.category === 'http' ? (item.ip || '') : humanEvent(item.event)}{item.resource ? ' · ' + item.resource : ''}</small></div></td>
                <td className="ac-who">{item.actor_email ? <><b>{item.actor_email}</b><small>{item.actor_role || ''}</small></> : <span className="ac-muted">anonymous</span>}</td>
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
  const copy = async text => { try { await navigator.clipboard.writeText(text); notify.success('Copied') } catch { notify.error('Copy failed') } }
  const fields = entry ? [
    ['When', dateTime(entry.created_at)], ['Level', entry.level], ['Area', CATEGORY_META[entry.category]?.label],
    ['Event', humanEvent(entry.event)], ['User', entry.actor_email], ['Role', entry.actor_role], ['User ID', entry.actor_id],
    ['IP address', entry.ip], ['Request', entry.method && `${entry.method} ${entry.path}`], ['Status', entry.status_code],
    ['Duration', entry.duration_ms != null && `${entry.duration_ms} ms`], ['Resource', entry.resource],
    ['Request ID', entry.request_id], ['Device', entry.user_agent],
  ].filter(([, v]) => v !== null && v !== undefined && v !== '' && v !== false) : []
  return <div className="ac-drawer-wrap" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <aside className="ac-drawer" role="dialog" aria-modal="true" aria-label="Log entry">
      <header><div>{entry && <CategoryBadge category={entry.category}/>}<h2>{entry ? (entry.message || humanEvent(entry.event)) : 'Loading…'}</h2></div>
        <button className="ac-icon-btn" onClick={onClose} aria-label="Close"><X size={18}/></button></header>
      {!entry ? <div className="ac-pad"><Loader label="Loading entry"/></div> : <div className="ac-drawer-body">
        <dl className="ac-dl">{fields.map(([k, v]) => <React.Fragment key={k}><dt>{k}</dt><dd className={['Request ID', 'User ID', 'Request', 'IP address'].includes(k) ? 'mono' : ''}>{String(v)}</dd></React.Fragment>)}</dl>
        <div className="ac-json-head"><h4>Details</h4><button className="ac-link" onClick={() => copy(JSON.stringify(entry, null, 2))}><Copy size={13}/> Copy entry</button></div>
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
  useEffect(() => { api('/admin/students').then(setRows).catch(e => notify.error(e.message)) }, [])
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
          <td><div className="ac-person"><span className="ac-avatar sm">{s.email[0].toUpperCase()}</span><b>{s.email}</b></div></td>
          <td>{formatDate(s.joined)}</td><td>{timeAgo(s.last_active)}</td><td className="num">{s.predictions}</td><td className="num">{s.paid_reports}</td><td className="num">{rupees(s.spent_inr)}</td>
        </tr>)}</tbody></table>
        {!shown.length && <div className="ac-empty"><Users size={22}/><b>No students found</b></div>}
      </div>}
    </section>
    {open && <StudentDrawer id={open} onClose={() => setOpen(null)}/>}
  </Section>
}

function StudentDrawer({id, onClose}) {
  const [s, setS] = useState(null)
  useEffect(() => { api('/admin/students/' + id).then(setS).catch(e => { notify.error(e.message); onClose() }) }, [id, onClose])
  useEffect(() => { const fn = e => e.key === 'Escape' && onClose(); window.addEventListener('keydown', fn); return () => window.removeEventListener('keydown', fn) }, [onClose])
  return <div className="ac-drawer-wrap" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <aside className="ac-drawer" role="dialog" aria-modal="true" aria-label="Student">
      <header><div><span className="ac-cat ac-cat-auth"><Users size={12}/>Student</span><h2>{s?.email || 'Loading…'}</h2></div><button className="ac-icon-btn" onClick={onClose} aria-label="Close"><X size={18}/></button></header>
      {!s ? <div className="ac-pad"><Loader label="Loading student"/></div> : <div className="ac-drawer-body">
        <dl className="ac-dl"><dt>Joined</dt><dd>{dateTime(s.joined)}</dd><dt>Student ID</dt><dd className="mono">{s.id}</dd></dl>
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
    </aside>
  </div>
}

/* ---------- payments ---------- */

function Payments() {
  const [rows, setRows] = useState(null), [q, setQ] = useState(''), [status, setStatus] = useState('')
  useEffect(() => { api('/admin/payments').then(setRows).catch(e => notify.error(e.message)) }, [])
  const shown = (rows || []).filter(p => (!status || p.status === status) && [p.order_id, p.email, p.exam].join(' ').toLowerCase().includes(q.toLowerCase()))
  const paid = (rows || []).filter(p => p.status === 'PAID')
  const statuses = [...new Set((rows || []).map(p => p.status))]
  return <Section title="Payments" lead="Checkout orders and their verified status.">
    <div className="ac-kpis three">
      <div className="ac-kpi"><div className="ac-kpi-top"><span>Collected</span><Wallet size={16}/></div><strong><CountUp value={paid.reduce((t, p) => t + p.amount_inr, 0)} format={v => rupees(Math.round(v))}/></strong><small>{paid.length} paid orders</small></div>
      <div className="ac-kpi"><div className="ac-kpi-top"><span>Orders</span><CreditCard size={16}/></div><strong><CountUp value={(rows || []).length}/></strong><small>All checkout attempts</small></div>
      <div className="ac-kpi"><div className="ac-kpi-top"><span>Conversion</span><Gauge size={16}/></div><strong>{rows?.length ? Math.round((paid.length / rows.length) * 100) : 0}%</strong><small>Orders that were paid</small></div>
    </div>
    <div className="ac-filters">
      <div className="ac-search"><Search size={15}/><input value={q} onChange={e => setQ(e.target.value)} placeholder="Search order, email or exam" aria-label="Search payments"/></div>
      <div className="ac-seg"><button className={!status ? 'on' : ''} onClick={() => setStatus('')}>All</button>{statuses.map(s => <button key={s} className={status === s ? 'on' : ''} onClick={() => setStatus(s)}>{s.toLowerCase()}</button>)}</div>
    </div>
    <section className="ac-card ac-card-flush">
      {!rows ? <div className="ac-pad"><Loader label="Loading payments"/></div> : <div className="ac-table-wrap"><table className="ac-table">
        <thead><tr><th>Order</th><th>Student</th><th>Report</th><th className="num">Amount</th><th>Status</th><th>When</th></tr></thead>
        <tbody>{shown.map(p => <tr key={p.order_id}>
          <td className="mono">{p.order_id}</td><td>{p.email}</td><td>{p.exam ? `${p.exam} · ${Number(p.rank).toLocaleString('en-IN')}` : '—'}</td>
          <td className="num">{rupees(p.amount_inr)}</td><td><StatusPill status={p.status}/></td><td title={dateTime(p.date)}>{timeAgo(p.date)}</td>
        </tr>)}</tbody></table>
        {!shown.length && <div className="ac-empty"><Wallet size={22}/><b>No payments found</b></div>}
      </div>}
    </section>
  </Section>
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
