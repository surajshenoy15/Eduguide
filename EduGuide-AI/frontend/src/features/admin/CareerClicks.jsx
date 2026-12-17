// Who opened which job, internship, paper or news link from the Careers page.
import React, {useCallback, useEffect, useState} from 'react'
import {Download, MousePointerClick, Search} from 'lucide-react'
import {Loader, notify} from '../../components/UI'
import {api} from '../../lib/api'
import {Section, dateTime, timeAgo} from './kit'

const KINDS = [['', 'All'], ['job', 'Jobs'], ['internship', 'Internships'], ['research', 'Papers'], ['news', 'News']]
const WINDOWS = [['24h', 'Last 24 hours'], ['7d', 'Last 7 days'], ['30d', 'Last 30 days'], ['90d', 'Last 90 days']]
const LABEL = {job: 'Job', internship: 'Internship', research: 'Paper', news: 'News', roadmap: 'Roadmap'}

export default function CareerClicks() {
  const [filters, setFilters] = useState({window: '7d', kind: '', q: ''})
  const [search, setSearch] = useState('')
  const [data, setData] = useState(null)
  const load = useCallback(() => api('/admin/career-clicks?' + new URLSearchParams(Object.entries(filters).filter(([, v]) => v))).then(setData).catch(e => notify.error(e.message)), [filters])
  useEffect(() => { load(); const t = setInterval(load, 20000); return () => clearInterval(t) }, [load])
  useEffect(() => { const t = setTimeout(() => setFilters(f => ({...f, q: search.trim()})), 300); return () => clearTimeout(t) }, [search])
  const exportCsv = () => {
    const head = ['when', 'type', 'title', 'company', 'who', 'device', 'location', 'ip', 'link']
    const esc = v => { const s = String(v ?? ''); const t = /^[=+\-@]/.test(s) ? "'" + s : s; return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t }
    const csv = [head, ...data.items.map(r => [r.at, r.kind, r.title, r.provider, r.who || 'visitor', r.device, r.location, r.ip, r.url])].map(r => r.map(esc).join(',')).join('\n')
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv'})); a.download = 'career-clicks.csv'; a.click()
  }

  return <Section title="Career clicks" lead="Every job, internship, paper and news link opened from the Careers page: who, when, from which device and where."
    actions={data?.items.length > 0 && <button className="btn btn-secondary" onClick={exportCsv}><Download size={17}/><span>Export CSV</span></button>}>
    {!data ? <Loader label="Loading clicks"/> : <>
      <div className="ac-kpis">
        {[['Links opened', data.totals.opens], ['People', data.totals.people], ['Signed-in students', data.totals.signed_in]].map(([l, v]) =>
          <div className="ac-kpi" key={l}><div className="ac-kpi-top"><span>{l}</span></div><strong>{v.toLocaleString('en-IN')}</strong></div>)}
      </div>
      <div className="ac-filters">
        <div className="ac-search"><Search size={15}/><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Title, company or student email" aria-label="Search clicks"/></div>
        <select className="ac-select" value={filters.window} onChange={e => setFilters(f => ({...f, window: e.target.value}))} aria-label="Time range">{WINDOWS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        <div className="ac-seg" role="group" aria-label="Type">{KINDS.map(([v, l]) => <button key={l} className={filters.kind === v ? 'on' : ''} aria-pressed={filters.kind === v} onClick={() => setFilters(f => ({...f, kind: v}))}>{l}</button>)}</div>
      </div>
      {data.top.length > 0 && <section className="ac-card"><div className="ac-card-head"><div><h3>Most opened</h3></div></div>
        <table className="ac-table compact"><thead><tr><th>Link</th><th>Type</th><th className="num">Opens</th><th className="num">People</th></tr></thead>
          <tbody>{data.top.map(t => <tr key={t.url}><td><a href={t.url} target="_blank" rel="noopener noreferrer">{t.title}</a><small>{t.provider}</small></td><td>{LABEL[t.kind]}</td><td className="num">{t.opens}</td><td className="num">{t.people}</td></tr>)}</tbody></table></section>}
      <section className="ac-card ac-card-flush"><div className="ac-table-wrap"><table className="ac-table">
        <thead><tr><th>When</th><th>Opened</th><th>Who</th><th>Device and location</th></tr></thead>
        <tbody>{data.items.map((r, i) => <tr key={r.at + i}>
          <td title={dateTime(r.at)}>{timeAgo(r.at)}</td>
          <td><a href={r.url} target="_blank" rel="noopener noreferrer"><b>{r.title}</b></a><small>{[LABEL[r.kind], r.provider, r.job_location].filter(Boolean).join(' · ')}</small></td>
          <td>{r.who ? <b>{r.who}</b> : <span className="ac-muted">Visitor, not signed in</span>}</td>
          <td className="ac-from">{r.device || '—'}<small>{[r.location, r.ip].filter(Boolean).join(' · ')}</small></td>
        </tr>)}</tbody></table>
        {!data.items.length && <div className="ac-empty"><MousePointerClick size={22}/><b>No links opened yet</b><span>They appear here as people use the Careers page.</span></div>}
      </div></section>
    </>}
  </Section>
}
