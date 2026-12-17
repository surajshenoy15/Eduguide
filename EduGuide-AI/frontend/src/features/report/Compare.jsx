// Two or three seats side by side: name and code in the header, facts grouped below.
import React from 'react'
import {MessageCircle, X} from 'lucide-react'
import {askAssistant} from '../../lib/assistant'
import {ASK_COMPARE, GROUP_COPY, against, compareContext, fmt, range, lakh, rupee} from './shared'

const NONE = 'Not published'

/** [section, [[label, value]]] for one seat. A fact we don't hold says so, so a blank never reads as zero. */
function facts(s, report) {
  const f = s.facts, place = f.placement
  return [
    ['Your chances', [
      ['Your chance', `${s.band}. ${GROUP_COPY[s.band].short}`],
      ['Last closing rank', s.last == null ? NONE : `${fmt(s.last)} (${s.year})`],
      ['Against your rank', against(report.rank, s.last)],
      ['Expected cutoff', s.estimate == null ? 'Not enough past data' : `About ${fmt(s.estimate)} (our estimate)`],
      ['Likely range', range(s) || 'Not available'],
      ['Earlier closing ranks', s.history.slice(1, 4).map(h => `${h.year}: ${fmt(h.rank)}`).join(', ') || 'None on record'],
    ]],
    ['The college', [
      ['Branch', s.branch],
      ['Place', [s.campus, s.city].filter(Boolean).join(', ') || 'Not listed'],
      ['NIRF rank, engineering', f.nirf ? `${f.nirf.band} in India (${f.nirf.year})` : 'No rank on record'],
      ['Demand', f.demand ? `Top ${f.demand.top_percent}% of ${report.exam} colleges (${f.demand.year})` : 'Not enough data'],
      ['Autonomous', f.autonomous ? 'Yes' : 'Not stated'],
      ['Branches with seats', f.branches ? `${f.branches} (2025)` : 'Not listed'],
    ]],
    ['Placements and cost', [
      ['Median salary', place?.median_inr ? `${lakh(place.median_inr)} a year (${place.year})` : NONE],
      ['Graduates placed', place?.placed_percent ? `${place.placed_percent}% (${place.year})` : place?.placed ? `${fmt(place.placed)} students (${place.year})` : NONE],
      ...(report.exam === 'COMEDK' ? [
        ['Yearly fee', f.fee ? `${rupee(f.fee.annual_inr)} (${f.fee.year})` : NONE],
        ['Seats in this branch', f.seats ? `${f.seats.total} (${f.seats.year})` : NONE],
      ] : []),
    ]],
  ]
}

export default function Compare({report, seats, toggleCompare, goPart, listed}) {
  if (seats.length < 2) return <div className="rw-empty">
    <h2>{seats.length ? 'Pick one more to compare' : 'Pick two or three to compare'}</h2>
    <p>In My list, tap <b>Select to compare</b> on the colleges you're deciding between.</p>
    <button type="button" className="rw-btn primary" onClick={() => goPart(listed ? 'list' : 'colleges')}>{listed ? 'Go to My list' : 'Add colleges first'}</button>
  </div>

  const table = seats.map(s => facts(s, report))
  const sources = seats.filter(s => s.facts.placement?.url || s.facts.nirf || s.facts.fee)
  return <div>
    <div className="rw-list-head"><h2>Compare</h2><p>Rows in bold are where these colleges differ.</p></div>
    <div className="cmp-scroll" tabIndex={0} role="region" aria-label="Comparison table">
      <table className={'cmp-table n' + seats.length}>
        <thead><tr><td/>{seats.map(s => <th key={s.id} scope="col">
          <span className="cmp-name">{s.college}</span><span className="cmp-code">{s.code ? `Code ${s.code}` : 'No code'}</span>
          <button type="button" className="rw-icon cmp-x" onClick={() => toggleCompare(s.id)} aria-label={`Remove ${s.college} from compare`}><X size={16}/></button></th>)}</tr></thead>
        {table[0].map(([section, rows], g) => <tbody key={section}>
          <tr className="cmp-section"><th scope="colgroup" colSpan={seats.length + 1}>{section}</th></tr>
          {rows.map(([label], i) => {
            const values = table.map(t => t[g][1][i][1])
            return <tr key={label} className={new Set(values).size > 1 ? 'differs' : ''}><th scope="row">{label}</th>{values.map((v, j) => <td key={seats[j].id}>{v}</td>)}</tr>
          })}</tbody>)}
      </table>
    </div>
    <div className="rw-list-foot">
      <button type="button" className="rw-btn primary" onClick={() => askAssistant(ASK_COMPARE, compareContext(report, seats))}>
        <MessageCircle size={17} aria-hidden="true"/>Ask AI which suits me better</button>
      <button type="button" className="rw-btn" onClick={() => goPart('list')}>Change selection</button>
    </div>
    {sources.length > 0 && <div className="cmp-sources"><p>Placement figures are for the whole college, not one branch, as reported to NIRF. Demand comes from 2025 Round 1 General Merit closing ranks.</p>
      <ul>{sources.map(s => <li key={s.id}>{s.college}: {[
        s.facts.nirf && <a key="n" href={s.facts.nirf.url} target="_blank" rel="noopener noreferrer">NIRF</a>,
        s.facts.placement && <a key="p" href={s.facts.placement.url} target="_blank" rel="noopener noreferrer">placements ({s.facts.placement.source})</a>,
        s.facts.fee && <a key="f" href={s.facts.fee.url} target="_blank" rel="noopener noreferrer">COMEDK fees</a>,
      ].filter(Boolean).flatMap((x, i) => (i ? [', ', x] : [x]))}</li>)}</ul></div>}
  </div>
}
