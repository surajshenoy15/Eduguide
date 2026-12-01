import React, {useEffect, useState} from 'react'
import {Bookmark, GitCompareArrows, Info, LoaderCircle, ShieldCheck, X} from 'lucide-react'
import {Button, notify} from '../components/UI'
import {api,formatRank} from '../lib/api'

const fitLabels = {
  historically_within: 'Safer historical fit',
  near_historical_cutoff: 'Target historical fit',
  historically_above: 'Reach historical fit',
}

const cutoff = item => formatRank(item.closing_rank)

export default function ShortlistCompare({reportId, items, savedIds, saving, onToggle, onBrowse}) {
  const [selected, setSelected] = useState([])
  const [comparison, setComparison] = useState(null)
  const [comparing, setComparing] = useState(false)
  const catalogue = new Map(items.filter(x => x.programme_id).map(x => [x.programme_id, x]))
  const saved = savedIds.map(id => catalogue.get(id)).filter(Boolean)

  useEffect(() => {
    setSelected(previous => previous.filter(id => savedIds.includes(id)))
    setComparison(null)
  }, [savedIds.join('|')])

  const choose = id => setSelected(previous => {
    if (previous.includes(id)) return previous.filter(x => x !== id)
    if (previous.length === 3) {
      notify.info('Compare up to 3 programmes at once')
      return previous
    }
    return [...previous, id]
  })

  const compare = async () => {
    if (selected.length < 2 || selected.length > 3) return
    setComparing(true)
    setComparison(null)
    try {
      const data = await api(`/predictions/${reportId}/compare`, {
        method: 'POST', body: {programme_ids: selected},
      })
      setComparison(data)
      notify.success('Comparison ready')
    } catch (error) {
      notify.error(error.message)
    } finally {
      setComparing(false)
    }
  }

  const comparisonRows = comparison ? [
    ['College', p => p.college || 'Not available'],
    ['Engineering branch', p => p.canonical_branch_label || p.branch || 'Not available'],
    ['Exam category / quota', p => `${p.category || '—'} / ${p.quota || 'GENERAL'}`],
    ['Historical closing rank', cutoff],
    ['Data year and round', p => `${p.year || '—'} · ${p.round || '—'}`],
    ['Historical fit', p => fitLabels[p.fit] || 'Not assessed'],
    ['Branch and interest explanation', p => p.interest_note || 'Not assessed'],
  ] : []

  return <section className="shortlist-page" aria-label="Saved college programmes and comparison">
    <div className="shortlist-heading">
      <div><h2>Saved colleges and branches</h2><p>Save up to 20 programmes from this purchased report. Choose 2 or 3 to compare historical evidence.</p></div>
      <span className="shortlist-counter"><Bookmark size={16}/> {saved.length}/20 saved</span>
    </div>

    {!saved.length ? <div className="empty-state shortlist-empty">
      <Bookmark size={32}/><h3>Your shortlist is empty</h3>
      <p>Find programmes on the College matches tab and select Save. Your choices will remain with this report.</p>
      <Button onClick={onBrowse}>Browse college matches</Button>
    </div> : <>
      <div className="shortlist-actions"><span>{selected.length} of 2–3 selected for comparison</span>
        <Button onClick={compare} loading={comparing} disabled={selected.length < 2 || selected.length > 3 || Boolean(saving)} icon={GitCompareArrows}>
          Compare selected
        </Button>
      </div>
      <div className="shortlist-items">
        {saved.map(item => <div className="shortlist-item" key={item.programme_id}>
          <label className="shortlist-select">
            <input type="checkbox" checked={selected.includes(item.programme_id)}
              disabled={!selected.includes(item.programme_id) && selected.length >= 3}
              onChange={() => choose(item.programme_id)}
              aria-label={`Compare ${item.college}, ${item.canonical_branch_label||item.branch}`}/>
            <span className="shortlist-item-title"><strong>{item.college}</strong><small>{item.canonical_branch_label||item.branch} · {item.branch_code}</small></span>
          </label>
          <div className="shortlist-cutoff"><small>{item.year} · {item.round}</small><strong>{cutoff(item)}</strong></div>
          <button className="shortlist-remove" type="button" disabled={Boolean(saving)}
            onClick={() => onToggle(item.programme_id)} aria-label={`Remove ${item.college}, ${item.canonical_branch_label||item.branch}`}>
            <X size={17}/><span>Remove</span>
          </button>
        </div>)}
      </div>
    </>}

    {comparison && <div className="compare-card" aria-live="polite">
      <div className="compare-card-head"><div><h3>Side-by-side comparison</h3><p>Only fields present in this paid report are compared. Placement figures and live seat availability are not verified.</p></div></div>
      {comparison.is_demo && <div className="demo-banner" role="note">Demonstration data only — these are not actual counselling records.</div>}
      <div className="compare-overflow" tabIndex={0} role="region" aria-label="Programme comparison, scroll horizontally on narrow screens">
        <table className="compare-table"><thead><tr><th scope="col">Comparison field</th>
          {comparison.programmes.map((p, i) => <th key={p.programme_id} scope="col">Option {i + 1}<span>{p.college}</span></th>)}
        </tr></thead><tbody>
          {comparisonRows.map(([label, read]) => <tr key={label}><th scope="row">{label}</th>
            {comparison.programmes.map(p => <td key={p.programme_id}>{read(p)}</td>)}
          </tr>)}
          <tr><th scope="row">Historical data source</th>{comparison.programmes.map(p => <td key={p.programme_id}>
            {p.source_url ? <a href={p.source_url} target="_blank" rel="noopener noreferrer">Open source document</a> : 'Not available'}
          </td>)}</tr>
        </tbody></table>
      </div>
      <div className="shortlist-disclaimer"><ShieldCheck size={18}/><p>{comparison.disclaimer}</p></div>
    </div>}
    <p className="shortlist-footnote"><Info size={16}/> Shortlists are private to this paid report. A saved college is not a confirmed option-entry choice or admission offer.</p>
  </section>
}
