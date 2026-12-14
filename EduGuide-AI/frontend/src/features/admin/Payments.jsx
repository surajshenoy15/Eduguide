// Every transaction, its full history, and refunds to the original payment source.
import React, {useCallback, useEffect, useState} from 'react'
import {ChevronLeft, ChevronRight, Copy, Download, RefreshCcw, RotateCcw, Search, Wallet} from 'lucide-react'
import {Button, Field, Loader, Modal, notify} from '../../components/UI'
import {api, rupees} from '../../lib/api'
import {Drawer, Facts, Section, StatusPill, copyText, dateTime, humanEvent, timeAgo} from './kit'

const STATUSES = [['', 'All'], ['PAID', 'Paid'], ['PENDING', 'Pending'], ['PART_REFUNDED', 'Part refunded'], ['REFUNDED', 'Refunded'], ['CLOSED', 'Closed']]
const WINDOWS = [['', 'All time'], ['24h', 'Last 24 hours'], ['7d', 'Last 7 days'], ['30d', 'Last 30 days'], ['90d', 'Last 90 days']]
const SOURCE = {student: 'Student', cashfree: 'Cashfree', staff: 'Staff', system: 'System'}
const money = n => '₹' + Number(n || 0).toLocaleString('en-IN', {minimumFractionDigits: Number.isInteger(Number(n)) ? 0 : 2, maximumFractionDigits: 2})

export default function Payments() {
  const [filters, setFilters] = useState({q: '', status: '', window: ''})
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [data, setData] = useState(null)
  const [open, setOpen] = useState(null)
  const query = new URLSearchParams(Object.entries(filters).filter(([, v]) => v)).toString()

  const load = useCallback(() => api(`/admin/payments?page=${page}&${query}`).then(setData).catch(e => notify.error(e.message)), [page, query])
  useEffect(() => { load() }, [load])
  useEffect(() => { const t = setTimeout(() => { setFilters(f => (f.q === search.trim() ? f : {...f, q: search.trim()})); setPage(1) }, 300); return () => clearTimeout(t) }, [search])
  const set = patch => { setFilters(f => ({...f, ...patch})); setPage(1) }

  const t = data?.totals
  return <Section title="Payments" lead={data?.gateway === 'simulated' ? 'Test mode: checkout is simulated and no money moves. Add Cashfree keys to go further.' : 'Every order, with its full history.'}
    actions={<a className="btn btn-secondary" href={'/api/v1/admin/payments/export?' + query}><Download size={17}/><span>Export CSV</span></a>}>
    {t && <div className="ac-kpis">
      {[['Collected', money(t.collected_inr), `${(t.counts.PAID || 0) + (t.counts.REFUNDED || 0)} paid orders`], ['Refunded', money(t.refunded_inr), 'Sent back to students'],
        ['Net', money(t.net_inr), 'Before gateway fees and taxes'], ['Not paid', t.counts.PENDING || 0, 'Orders opened but not paid']].map(([label, value, hint]) =>
        <div className="ac-kpi" key={label}><div className="ac-kpi-top"><span>{label}</span></div><strong>{value}</strong><small>{hint}</small></div>)}
    </div>}
    <div className="ac-filters">
      <div className="ac-search"><Search size={15}/><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Order, email, phone or bank reference" aria-label="Search payments"/></div>
      <select className="ac-select" value={filters.window} onChange={e => set({window: e.target.value})} aria-label="Time range">{WINDOWS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
      <div className="ac-seg" role="group" aria-label="Status">{STATUSES.map(([v, l]) => <button key={l} className={filters.status === v ? 'on' : ''} aria-pressed={filters.status === v} onClick={() => set({status: v})}>{l}</button>)}</div>
    </div>
    <section className="ac-card ac-card-flush">
      {!data ? <div className="ac-pad"><Loader label="Loading payments"/></div> : <>
        <div className="ac-table-wrap"><table className="ac-table">
          <thead><tr><th>Student</th><th>Report</th><th className="num">Amount</th><th>Method</th><th>Status</th><th>When</th></tr></thead>
          <tbody>{data.items.map(p => <tr key={p.order_id} onClick={() => setOpen(p.order_id)} tabIndex={0} onKeyDown={e => e.key === 'Enter' && setOpen(p.order_id)}>
            <td><b>{p.email}</b><small className="mono">{p.order_id}</small></td><td>{p.exam ? `${p.exam} rank ${Number(p.rank).toLocaleString('en-IN')}` : '—'}</td>
            <td className="num">{money(p.amount_inr)}{p.refunded_inr > 0 && <small>−{money(p.refunded_inr)}</small>}</td><td>{p.method || '—'}</td>
            <td><StatusPill status={p.status}/></td><td title={dateTime(p.date)}>{timeAgo(p.date)}</td></tr>)}</tbody></table>
          {!data.items.length && <div className="ac-empty"><Wallet size={22}/><b>No payments match</b><span>Try another status or time range.</span></div>}</div>
        <div className="ac-pager"><span>{data.total.toLocaleString('en-IN')} orders · page {data.page} of {data.pages}</span>
          <div><button className="ac-icon-btn" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page"><ChevronLeft size={16}/></button>
            <button className="ac-icon-btn" disabled={page >= data.pages} onClick={() => setPage(page + 1)} aria-label="Next page"><ChevronRight size={16}/></button></div></div>
      </>}
    </section>
    {open && <PaymentDrawer orderId={open} onClose={() => setOpen(null)} onChanged={load}/>}
  </Section>
}

function PaymentDrawer({orderId, onClose, onChanged}) {
  const [p, setP] = useState(null)
  const [refunding, setRefunding] = useState(false)
  const [busy, setBusy] = useState('')
  useEffect(() => { let on = true; setP(null); api('/admin/payments/' + orderId).then(r => on && setP(r)).catch(e => { notify.error(e.message); onClose() }); return () => { on = false } }, [orderId])

  const call = async (key, path, done) => {
    setBusy(key)
    try { setP(await api(path, {method: 'POST', body: {}})); notify.success(done); onChanged() } catch (e) { notify.error(e.message) } finally { setBusy('') }
  }
  if (!p) return <Drawer label="Payment" title="Loading…" onClose={onClose}><div className="ac-pad"><Loader label="Loading payment"/></div></Drawer>
  const g = p.gateway
  return <Drawer label="Payment" title={money(p.amount_inr)} badge={<StatusPill status={p.status}/>} onClose={onClose}>
    <div className="ac-drawer-body">
      <div className="ac-drawer-acts">
        {p.can_refund && p.refundable_inr > 0 && <Button icon={RotateCcw} onClick={() => setRefunding(true)}>Refund</Button>}
        {!p.simulated && <Button variant="secondary" icon={RefreshCcw} loading={busy === 'sync'} onClick={() => call('sync', `/admin/payments/${orderId}/sync`, 'Updated from Cashfree')}>Update from Cashfree</Button>}
        <Button variant="secondary" icon={Copy} onClick={() => copyText(JSON.stringify(p, null, 2))}>Copy all data</Button>
      </div>

      {p.refunds.length > 0 && <><h4 className="ac-subhead">Refunds</h4><ul className="ac-refunds">{p.refunds.map(r => <li key={r.refund_id}>
        <div><b>{money(r.amount_inr)}</b><StatusPill status={r.status}/><time title={dateTime(r.created_at)}>{timeAgo(r.created_at)}</time></div>
        <p>{r.reason}</p>
        <small>By {r.by || 'staff'}{r.close_report ? ', report closed on full refund' : ''}{r.gateway.refund_arn ? `. Bank reference ${r.gateway.refund_arn}` : ''}</small>
        {r.message && <small>{r.message}</small>}
        {r.status === 'PENDING' && <Button size="sm" variant="secondary" loading={busy === r.refund_id} onClick={() => call(r.refund_id, `/admin/payments/${orderId}/refund/${r.refund_id}/check`, 'Status checked')}>Check status</Button>}
      </li>)}</ul></>}

      <h4 className="ac-subhead">Payment</h4>
      <Facts mono={['Order', 'Cashfree payment', 'Bank reference']} rows={[['Order', p.order_id], ['Opened', dateTime(p.date)], ['Paid', p.paid_at && dateTime(p.paid_at)], ['Method', p.method],
        ['Paid from', g.method_details && Object.values(g.method_details).join(' · ')], ['Bank reference', p.bank_reference], ['Cashfree payment', p.provider_payment_id],
        ['Gateway message', g.message], ['Attempts', g.attempts], ['Refunded', p.refunded_inr > 0 && money(p.refunded_inr)], ['Can still refund', p.refundable_inr > 0 && money(p.refundable_inr)]]}/>
      <h4 className="ac-subhead">Student and report</h4>
      <Facts mono={['Report ID']} rows={[['Email', p.student?.email], ['Mobile', p.phone], ['Joined', p.student && dateTime(p.student.joined)],
        ['Report', p.report && `${p.report.exam} rank ${Number(p.rank).toLocaleString('en-IN')}, ${p.report.category}, round ${p.report.round}`], ['Branch', p.report?.branch],
        ['Location', p.report?.location === 'Any' ? 'Anywhere in Karnataka' : p.report?.location], ['Report status', humanEvent(p.report?.status)], ['Report ID', p.report?.id]]}/>

      <h4 className="ac-subhead">History ({p.events.length})</h4>
      <ol className="ac-trail">{p.events.map(e => <li key={e.id}>
        <div><b>{humanEvent(e.event)}</b><time>{dateTime(e.at)}</time></div>
        {e.message && <p>{e.message}</p>}
        <small>{[SOURCE[e.source] || e.source, e.actor, e.amount_inr != null && money(e.amount_inr), e.status && humanEvent(e.status.toLowerCase())].filter(Boolean).join(' · ')}</small>
        {(e.ip || e.device) && <small>{[e.device, e.location, e.ip].filter(Boolean).join(' · ')}</small>}
        {Object.keys(e.data).length > 0 && <details><summary>Data</summary><pre className="ac-json">{JSON.stringify({...e.data, request_id: e.request_id}, null, 2)}</pre></details>}
      </li>)}{!p.events.length && <li><small>This order was made before detailed history was recorded.</small></li>}</ol>
    </div>
    <RefundDialog open={refunding} payment={p} onClose={() => setRefunding(false)} onDone={next => { setP(next); setRefunding(false); onChanged() }}/>
  </Drawer>
}

function RefundDialog({open, payment, onClose, onDone}) {
  const [amount, setAmount] = useState('')
  const [reason, setReason] = useState('')
  const [close, setClose] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { if (open) { setAmount(String(payment.refundable_inr)); setReason(''); setClose(true); setError('') } }, [open])
  const value = Number(amount)
  const full = value === payment.refundable_inr
  const valid = value >= 1 && value <= payment.refundable_inr && reason.trim().length >= 3

  async function submit(e) {
    e.preventDefault()
    if (!valid || busy) return
    setBusy(true); setError('')
    try {
      const next = await api(`/admin/payments/${payment.order_id}/refund`, {method: 'POST', body: {amount_inr: full ? null : value, reason: reason.trim(), close_report: close}})
      const latest = next.refunds[0]
      if (latest.status === 'FAILED') notify.error('Refund refused: ' + (latest.message || 'Cashfree did not accept it'))
      else notify.success(latest.status === 'SUCCESS' ? `${money(latest.amount_inr)} refunded` : 'Refund sent to Cashfree. It usually completes within minutes.')
      onDone(next)
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  return <Modal open={open} onClose={() => !busy && onClose()} title="Refund payment"><form className="ac-modal-form" onSubmit={submit}>
    <h2>Refund {money(valid ? value : payment.refundable_inr)}?</h2>
    <p>{payment.simulated ? 'Test mode: this is recorded, but no money moves.' : `Cashfree sends it back to ${payment.method ? `the ${payment.method} account` : 'the account'} the student paid from. This can't be undone.`}</p>
    <Field label={`Amount in rupees (up to ${money(payment.refundable_inr)})`}><input className="input" inputMode="decimal" value={amount} onChange={e => setAmount(e.target.value.replace(/[^\d.]/g, ''))}/></Field>
    <Field label="Reason"><input className="input" autoFocus maxLength={300} value={reason} onChange={e => setReason(e.target.value)} placeholder="Student asked for a refund"/></Field>
    {full && <label className="ac-check"><input type="checkbox" checked={close} onChange={e => setClose(e.target.checked)}/><span>Close the report, so the student can no longer open it</span></label>}
    {error && <div className="ac-alert" role="alert">{error}</div>}
    <div className="ac-modal-acts"><Button type="button" variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button><Button type="submit" loading={busy} disabled={!valid}>Refund {valid ? money(value) : ''}</Button></div>
  </form></Modal>
}
