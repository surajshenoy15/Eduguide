// My list: only what the student added, in their order.
import React, {useState} from 'react'
import {ArrowDown, ArrowUp, Check, Columns2, Download, Square, X} from 'lucide-react'
import {BrandLoader} from '../../components/Motion'
import {api} from '../../lib/api'
import {bandClass, fmt, saveFile} from './shared'

export default function MyList({report, rows, move, remove, open, goPart, compareIds, toggleCompare, say}) {
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  async function savePdf() {
    if (saving) return
    setSaving(true); setError('')
    try {
      const file = await api(`/reports/${report.id}/list-pdf`, {method: 'POST', body: {programme_ids: rows.map(r => r.id)}, raw: true})
      await saveFile(file, 'NammaCollege-my-list.pdf')
      say('Your list is saved as a PDF')
    } catch (e) { setError(e.message) } finally { setSaving(false) }
  }

  if (!rows.length) return <div className="rw-empty">
    <h2>Your list is empty</h2>
    <p>Tap <b>Add</b> on a college to put it here, then arrange them in the order you want.</p>
    <button type="button" className="rw-btn primary" onClick={() => goPart('colleges')}>Go to Colleges</button>
  </div>

  const picked = compareIds.length
  return <div className="rw-mylist">
    <div className="rw-list-head">
      <h2>My list <span className="rw-count">{rows.length}</span></h2>
      <p>Put the one you want most at the top. You get the highest choice still open at your rank, so a stretch on top never costs you a safer seat.</p>
    </div>
    <ol className="rw-list">{rows.map((r, i) => {
      const on = compareIds.includes(r.id)
      return <li key={r.id}>
        <span className="rw-pos" aria-hidden="true">{i + 1}</span>
        <button type="button" className="rw-list-main" onClick={() => open(r.id)}>
          <b>{r.college}</b><small>{r.branch}{r.code ? ` · ${r.code}` : ''}</small>
          <small className="rw-tag"><i className={'rw-dot ' + bandClass(r.band)} aria-hidden="true"/>{r.band} · closed at {fmt(r.last)} in {r.year}</small>
        </button>
        <span className="rw-list-acts">
          <button type="button" className={'rw-select-cmp' + (on ? ' on' : '')} aria-pressed={on} aria-label={`Select to compare: ${r.college}`} onClick={() => toggleCompare(r.id)}>
            {on ? <Check size={16} aria-hidden="true"/> : <Square size={16} aria-hidden="true"/>}{on ? 'Selected' : 'Select to compare'}</button>
          <button type="button" className="rw-icon" onClick={() => move(r.id, -1)} disabled={i === 0} aria-label={`Move ${r.college} up`}><ArrowUp size={18}/></button>
          <button type="button" className="rw-icon" onClick={() => move(r.id, 1)} disabled={i === rows.length - 1} aria-label={`Move ${r.college} down`}><ArrowDown size={18}/></button>
          <button type="button" className="rw-icon" onClick={() => remove(r.id)} aria-label={`Remove ${r.college}`}><X size={18}/></button>
        </span>
      </li>
    })}</ol>
    {error && <p className="rw-inline-err" role="alert">{error}</p>}
    <div className="rw-list-foot">
      <button type="button" className="rw-btn primary" onClick={savePdf} disabled={saving}>{saving ? <BrandLoader small/> : <Download size={17} aria-hidden="true"/>}{saving ? 'Saving' : 'Save as PDF'}</button>
      <button type="button" className="rw-btn" disabled={picked < 2} onClick={() => goPart('compare')}><Columns2 size={17} aria-hidden="true"/>{picked > 1 ? `Compare ${picked} colleges` : 'Compare'}</button>
      {picked < 2 && <p className="rw-fine">{picked ? 'Select one more to compare.' : 'Select two or three to compare them side by side.'}</p>}
    </div>
  </div>
}
