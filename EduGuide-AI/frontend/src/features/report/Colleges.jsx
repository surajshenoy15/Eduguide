// Colleges that fit the rank, in three plain groups.
import React, {useMemo, useState} from 'react'
import {Check, ChevronDown, Plus, Search} from 'lucide-react'
import {GROUPS, GROUP_COPY, bandClass, fmt, range, inGroup, matches, placeOf} from './shared'

const SHOW = 6
const FIRST = {'Long shot': 2}

function SeatRow({seat, inList, add, remove, open}) {
  return <li className="rw-row">
    <button type="button" className="rw-row-main" onClick={() => open(seat.id)}>
      <span className="rw-row-name">{seat.college}</span>
      <span className="rw-row-prog">{seat.branch}</span>
      <span className="rw-row-meta">{placeOf(seat)}</span>
    </button>
    <div className="rw-row-rank">
      <b>{fmt(seat.last)}</b>
      <small>{seat.year} closing rank</small>
      {seat.estimate != null && <small title={range(seat) && 'Likely range ' + range(seat)}>Expected about {fmt(seat.estimate)}</small>}
    </div>
    <button type="button" className={'rw-add' + (inList ? ' on' : '')} aria-pressed={inList}
      aria-label={`${inList ? 'Remove from' : 'Add to'} My list: ${seat.college}, ${seat.branch}`} onClick={() => (inList ? remove(seat.id) : add(seat.id))}>
      {inList ? <Check size={18} aria-hidden="true"/> : <Plus size={18} aria-hidden="true"/>}<span>{inList ? 'Added' : 'Add'}</span>
    </button>
  </li>
}

function Group({band, seats, listed, ...actions}) {
  const [all, setAll] = useState(false)
  const show = FIRST[band] || SHOW
  if (!seats.length) return null
  return <section className={'rw-fam ' + bandClass(band)} aria-labelledby={bandClass(band)}>
    <div className="rw-group-head"><h3 id={bandClass(band)}>{band === 'Long shot' ? 'Long shots' : band} <span className="rw-count">{seats.length}</span></h3><p>{GROUP_COPY[band].help}</p></div>
    <ul className="rw-rows">{(all ? seats : seats.slice(0, show)).map(s => <SeatRow key={s.id} seat={s} inList={listed.has(s.id)} {...actions}/>)}</ul>
    {seats.length > show && !all && <button type="button" className="rw-more" onClick={() => setAll(true)}>Show all {seats.length}<ChevronDown size={16} aria-hidden="true"/></button>}
  </section>
}

export default function Colleges({seats, branches = [], report, ...rest}) {
  const [pref, setPref] = useState(0)
  const [query, setQuery] = useState('')
  const [city, setCity] = useState('')
  const cities = useMemo(() => [...new Set(seats.map(s => s.city).filter(Boolean))].sort(), [seats])
  const shown = seats.filter(s => (!pref || s.preference === pref) && (!city || s.city === city) && matches(s, query))
  if (!seats.length) return <div className="rw-empty"><h2>No matching colleges</h2><p>We found no published closing ranks near your rank for this branch and place. Try another branch or “Anywhere in Karnataka”.</p></div>
  return <>
    {branches.length > 1 && <div className="rw-branches" role="group" aria-label="Branch">{['Both branches', ...branches].map((b, i) =>
      <button type="button" key={b} className={'rw-pill' + (pref === i ? ' on' : '')} aria-pressed={pref === i} onClick={() => setPref(i)}>{b}</button>)}</div>}
    {report?.round_no >= 3 && <p className="rw-note"><b>Round 3 moves a lot.</b> In 2026, KCET Round 3 cutoffs closed up to twice as late as Round 2. Expected cutoffs here allow for that, but keep more Safer choices in your list.</p>}
    <div className="rw-filters">
      <div className="rw-search"><Search size={18} aria-hidden="true"/><label className="rw-sr" htmlFor="rw-q">Find a college</label>
        <input id="rw-q" type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search colleges" autoComplete="off" spellCheck={false}/></div>
      {cities.length > 1 && <><label className="rw-sr" htmlFor="rw-city">City</label>
        <select id="rw-city" className="rw-select" value={city} onChange={e => setCity(e.target.value)}><option value="">All places</option>{cities.map(c => <option key={c}>{c}</option>)}</select></>}
    </div>
    {!shown.length && <div className="rw-empty"><h2>Nothing matches “{query || city}”</h2><p>Try a shorter name or the college code.</p>
      <button type="button" className="rw-btn" onClick={() => { setQuery(''); setCity('') }}>Clear search</button></div>}
    {GROUPS.map(band => <Group key={band + query + city + pref} band={band} seats={inGroup(shown, band)} {...rest}/>)}
  </>
}
