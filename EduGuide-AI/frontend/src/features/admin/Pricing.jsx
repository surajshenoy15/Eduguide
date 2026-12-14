import React, {useEffect, useState} from 'react'
import {Button, Field, Loader, notify} from '../../components/UI'
import {api, rupees} from '../../lib/api'
import {Section, dateTime} from './kit'

export default function Pricing() {
  const [data, setData] = useState(null)
  const [price, setPrice] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const show = d => { setData(d); setPrice(String(d.price_inr)); setNote('') }
  useEffect(() => { api('/admin/pricing').then(show).catch(e => notify.error(e.message)) }, [])
  if (!data) return <Loader label="Loading price"/>

  const value = Number(price)
  const valid = Number.isInteger(value) && value >= data.min_inr && value <= data.max_inr
  const changed = valid && value !== data.price_inr
  async function save(e) {
    e.preventDefault()
    if (!changed || busy) return
    setBusy(true)
    try { show(await api('/admin/pricing', {method: 'PUT', body: {price_inr: value, note}})); notify.success(`Reports now cost ${rupees(value)}`) }
    catch (err) { notify.error(err.message) } finally { setBusy(false) }
  }

  return <Section title="Pricing" lead="What a student pays for one College Intelligence report.">
    <div className="ac-grid-2">
      <form className="ac-card ac-price" onSubmit={save}>
        <div className="ac-card-head"><div><h3>Report price</h3><p>Live now: {rupees(data.price_inr)}</p></div></div>
        <div className="ac-price-field"><span>₹</span><input aria-label="Price in rupees" inputMode="numeric" maxLength={4} value={price} onChange={e => setPrice(e.target.value.replace(/\D/g, ''))}/></div>
        <div className="ac-quick" role="group" aria-label="Common prices">{[30, 49, 99].map(n => <button type="button" key={n} className={value === n ? 'on' : ''} aria-pressed={value === n} onClick={() => setPrice(String(n))}>{rupees(n)}</button>)}</div>
        {!valid && <p className="ac-err-text" role="alert">Enter a whole number from {data.min_inr} to {data.max_inr.toLocaleString('en-IN')}.</p>}
        <Field label="Note for the history (optional)"><input className="input" maxLength={200} value={note} onChange={e => setNote(e.target.value)} placeholder="Admission season offer"/></Field>
        <Button type="submit" loading={busy} disabled={!changed}>{changed ? `Change price to ${rupees(value)}` : 'Change price'}</Button>
        <p className="ac-hint">It changes at once on the home page, at checkout, in Cashfree and in the chatbot's answers. Reports already paid for are not affected.</p>
      </form>
      <section className="ac-card">
        <div className="ac-card-head"><div><h3>Price history</h3></div></div>
        {data.history.length ? <ol className="ac-trail">{data.history.map(h => <li key={h.at}><div><b>{rupees(h.from)} to {rupees(h.to)}</b><time>{dateTime(h.at)}</time></div>{h.note && <p>{h.note}</p>}<small>{h.by}</small></li>)}</ol>
          : <p className="ac-hint">No changes yet.</p>}
      </section>
    </div>
  </Section>
}
