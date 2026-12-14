// Where an account is signed in, with a way to sign out the others.
import React, {useEffect, useState} from 'react'
import {Monitor, Smartphone} from 'lucide-react'
import {api} from '../lib/api'
import {Button, notify} from './UI'
import './devices.css'

const when = iso => {
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  return minutes < 5 ? 'active now' : minutes < 60 ? `active ${minutes} min ago` : minutes < 1440 ? `active ${Math.round(minutes / 60)} h ago` : `active ${Math.round(minutes / 1440)} d ago`
}

export function DeviceList({sessions, onEnd, busy}) {
  return <ul className="dv">{sessions.map(s => {
    const Icon = /phone|tablet/i.test(s.device || '') ? Smartphone : Monitor
    return <li key={s.id}><Icon size={20} aria-hidden="true"/>
      <div><b>{s.device || 'Unknown device'}</b><small>{[s.location, s.current ? 'this device' : when(s.last_seen_at)].filter(Boolean).join(' · ')}</small></div>
      {onEnd && !s.current && <Button type="button" size="sm" variant="outline" loading={busy === s.id} onClick={() => onEnd(s.id)}>Sign out</Button>}</li>
  })}</ul>
}

export default function MyDevices() {
  const [sessions, setSessions] = useState(null)
  const [busy, setBusy] = useState(false)
  const load = () => api('/auth/sessions', {silent: true}).then(r => setSessions(r.sessions)).catch(() => setSessions([]))
  useEffect(() => { load() }, [])
  if (!sessions?.length) return null
  async function endOthers() {
    setBusy(true)
    try { const r = await api('/auth/sessions/end-others', {method: 'POST', body: {}}); notify.success(r.ended === 1 ? 'Signed out 1 other device' : `Signed out ${r.ended} other devices`); await load() }
    catch (e) { notify.error(e.message) } finally { setBusy(false) }
  }
  return <section className="dv-card" aria-labelledby="dv-h">
    <div className="dv-head"><h2 id="dv-h">Where you're signed in</h2>
      {sessions.length > 1 && <Button type="button" size="sm" variant="outline" loading={busy} onClick={endOthers}>Sign out other devices</Button>}</div>
    <DeviceList sessions={sessions}/>
  </section>
}
