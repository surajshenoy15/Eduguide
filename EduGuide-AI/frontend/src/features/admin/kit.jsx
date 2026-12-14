// Small pieces shared by the console screens.
import React, {useEffect, useRef} from 'react'
import {X} from 'lucide-react'
import {notify} from '../../components/UI'

export function timeAgo(iso) {
  if (!iso) return '—'
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 45) return 'just now'
  if (s < 3600) return `${Math.round(s / 60)}m ago`
  if (s < 86400) return `${Math.round(s / 3600)}h ago`
  return `${Math.round(s / 86400)}d ago`
}
export const dateTime = iso => iso ? new Date(iso).toLocaleString('en-IN', {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit'}) : '—'
export const humanEvent = e => String(e || '').replace(/_/g, ' ')

const DONE = ['paid', 'published', 'success', 'ok', 'active']
const BAD = ['failed', 'error', 'cancelled', 'deactivated', 'blocked']
export function StatusPill({status}) {
  const value = String(status || '').toLowerCase()
  const tone = DONE.includes(value) ? 'ok' : BAD.includes(value) ? 'err' : 'warn'
  return <span className={'ac-pill ac-pill-' + tone}>{humanEvent(value) || '—'}</span>
}

export function Section({title, lead, actions, children}) {
  return <>
    <div className="ac-page-head"><div><h1>{title}</h1>{lead && <p>{lead}</p>}</div>{actions && <div className="ac-page-actions">{actions}</div>}</div>
    {children}
  </>
}

/** Details from the right. Esc closes it, unless a confirmation is open on top. */
export function Drawer({label, title, badge, onClose, children}) {
  const button = useRef(null)
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    const before = document.activeElement
    button.current?.focus()
    const onKey = e => { if (e.key === 'Escape' && !document.querySelector('.modal-backdrop')) close.current() }
    window.addEventListener('keydown', onKey)
    return () => { window.removeEventListener('keydown', onKey); before?.focus?.() }
  }, [])
  return <div className="ac-drawer-wrap" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <aside className="ac-drawer" role="dialog" aria-modal="true" aria-label={label}>
      <header><div>{badge}<h2>{title}</h2></div><button ref={button} className="ac-icon-btn" onClick={onClose} aria-label="Close"><X size={18}/></button></header>
      {children}
    </aside>
  </div>
}

/** Label and value pairs; empty values are left out. */
export function Facts({rows, mono = []}) {
  const shown = rows.filter(([, v]) => v !== null && v !== undefined && v !== '' && v !== false)
  return <dl className="ac-dl">{shown.map(([k, v]) => <React.Fragment key={k}><dt>{k}</dt><dd className={mono.includes(k) ? 'mono' : ''}>{v}</dd></React.Fragment>)}</dl>
}

export function Switch({checked, onChange, disabled, label}) {
  return <button type="button" role="switch" aria-checked={checked} aria-label={label} disabled={disabled} className="ac-switch" onClick={() => onChange(!checked)}><span/></button>
}

export const copyText = async text => {
  try { await navigator.clipboard.writeText(text); notify.success('Copied') } catch { notify.error('Copying is blocked. Select the text and copy it.') }
}
