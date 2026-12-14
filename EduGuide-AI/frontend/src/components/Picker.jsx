// A searchable dropdown for one choice or a few. Type to filter, arrows and Enter to choose,
// Backspace to remove the last choice, Esc to close.
import React, {useEffect, useId, useMemo, useRef, useState} from 'react'
import {Check, ChevronDown, X} from 'lucide-react'
import './picker.css'

const norm = text => String(text || '').toUpperCase().replace(/\bAND\b|&/g, ' ').replace(/[^A-Z0-9]/g, '')

function matches(option, term) {
  const q = norm(term)
  if (!q) return true
  const words = `${option.label} ${option.keywords || ''}`.split(/[\s,()·/-]+/).map(norm).filter(Boolean)
  // Short searches such as "CS" or "ME" must start a word; longer ones can match anywhere.
  return words.some(w => w.startsWith(q)) || (q.length > 3 && norm(option.label + (option.keywords || '')).includes(q))
}

/** Options for what was typed. "CS and AIML" finds both, in that order. */
export function search(options, query, many) {
  const whole = options.filter(o => matches(o, query))
  if (whole.length || !many) return {found: whole, pair: null}
  for (const split of [/\s+and\s+|[,&+/]/i, /\s+/]) {
    const terms = query.split(split).map(t => t.trim()).filter(Boolean)
    if (terms.length < 2) continue
    const best = [...new Set(terms.map(t => options.find(o => !o.disabled && matches(o, t))).filter(Boolean))]
    const found = [...new Set([...best, ...terms.flatMap(t => options.filter(o => matches(o, t)))])]
    if (found.length) return {found, pair: best.length === 2 ? best : null}
  }
  return {found: [], pair: null}
}

export default function Picker({id, label, optional, options, value, onChange, max = 1, placeholder, status = 'ready', error, hint}) {
  const listId = useId()
  const box = useRef(null), input = useRef(null), list = useRef(null)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const many = max > 1
  const byValue = useMemo(() => new Map(options.map(o => [o.value, o])), [options])
  const chosen = value.map(v => byValue.get(v) || {value: v, label: v})
  const full = many && value.length >= max
  const {found, pair} = useMemo(() => search(options, query, many), [options, query, many])
  const both = pair && !pair.some(o => value.includes(o.value)) && value.length + 2 <= max ? pair : null
  const rows = [...(both ? [{both, value: '__both', label: `${both[0].short || both[0].label} and ${both[1].short || both[1].label}`}] : []),
    ...found.filter(o => !many || !value.includes(o.value))]

  useEffect(() => { setActive(0) }, [query, open])
  useEffect(() => { if (open) list.current?.children[active]?.scrollIntoView?.({block: 'nearest'}) }, [active, open])

  const close = () => { setOpen(false); setQuery('') }
  const pick = option => {
    if (!option || option.disabled) return
    if (option.both) { onChange([...value, ...option.both.map(o => o.value)]); close(); return }
    if (!many) { onChange([option.value]); close(); return }
    const next = [...value, option.value]
    onChange(next); setQuery('')
    if (next.length >= max) close()
  }
  const remove = v => { onChange(value.filter(x => x !== v)); input.current?.focus() }

  const onKeyDown = e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      if (!open) return setOpen(true)
      const step = e.key === 'ArrowDown' ? 1 : -1
      setActive(i => (rows.length ? (i + step + rows.length) % rows.length : 0))
    } else if (e.key === 'Enter' && open && rows.length) { e.preventDefault(); pick(rows[active]) }
    else if (e.key === 'Escape' && open) { e.preventDefault(); e.stopPropagation(); close() }
    else if (e.key === 'Backspace' && many && !query && value.length) remove(value[value.length - 1])
  }

  const text = !many && chosen[0] ? chosen[0].label : ''
  const heading = option => option.group
  return <div className={'pk' + (open ? ' open' : '') + (error ? ' bad' : '')} ref={box}
    onBlur={e => { if (!box.current.contains(e.relatedTarget)) close() }}>
    <label htmlFor={id}>{label}{optional && <span> (optional)</span>}</label>
    <div className="pk-box" onMouseDown={e => { if (e.target !== input.current && !e.target.closest('button')) { e.preventDefault(); input.current?.focus(); setOpen(true) } }}>
      {many && chosen.map(o => <span className="pk-chip" key={o.value}>{o.short || o.label}
        <button type="button" onClick={() => remove(o.value)} aria-label={'Remove ' + o.label}><X size={14}/></button></span>)}
      <input id={id} ref={input} role="combobox" type="text" autoComplete="off" spellCheck={false} aria-expanded={open} aria-controls={listId}
        aria-activedescendant={open && rows[active] ? `${listId}-${active}` : undefined} aria-invalid={Boolean(error)} aria-describedby={error ? id + '-e' : undefined}
        readOnly={full} value={open ? query : text} placeholder={full ? '' : text || (value.length ? 'Add another' : placeholder)}
        onFocus={() => !full && setOpen(true)} onClick={() => !full && setOpen(true)} onChange={e => { setQuery(e.target.value); setOpen(true) }} onKeyDown={onKeyDown}/>
      <ChevronDown size={18} className="pk-arrow" aria-hidden="true"/>
    </div>
    {open && <ul className="pk-list" role="listbox" id={listId} ref={list} aria-label={label} onMouseDown={e => e.preventDefault()}>
      {rows.map((o, i) => <li key={o.value} id={`${listId}-${i}`} role="option" aria-selected={value.includes(o.value)} aria-disabled={o.disabled || undefined}
        className={(i === active ? 'on ' : '') + (heading(o) && heading(o) !== heading(rows[i - 1] || {}) ? 'first' : '')} data-group={heading(o)}
        onMouseEnter={() => setActive(i)} onClick={() => pick(o)}>
        <span>{o.both ? <>Choose both: <b>{o.label}</b></> : o.label}{o.note && <small>{o.note}</small>}</span>{value.includes(o.value) && <Check size={16} aria-hidden="true"/>}</li>)}
      {!rows.length && <li className="pk-none" role="option" aria-disabled="true" aria-selected="false">{status === 'loading' ? 'Loading…' : status === 'error' ? 'Could not load. Check your connection.' : `Nothing matches “${query}”`}</li>}
    </ul>}
    {error ? <small className="pk-error" id={id + '-e'}>{error}</small> : hint ? <small className="pk-hint">{hint}</small> : null}
  </div>
}
