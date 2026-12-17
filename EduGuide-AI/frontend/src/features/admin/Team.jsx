// Super admins decide who is staff, what each person can open, and switch access on or off.
import React, {useEffect, useState} from 'react'
import {Copy, Mail, Plus, LogOut} from 'lucide-react'
import {Button, Field, Loader, Modal, notify} from '../../components/UI'
import {DeviceList} from '../../components/Devices'
import {api} from '../../lib/api'
import {Drawer, Facts, Section, StatusPill, Switch, copyText, dateTime, timeAgo} from './kit'

const ROLE = {super_admin: 'Super admin', admin: 'Admin', data_admin: 'Data admin (older role)'}
const signIn = person => person.last_login && typeof person.last_login === 'object' ? person.last_login : null
const statusOf = p => (!p.is_active ? 'Deactivated' : p.invited ? 'Invited' : 'Active')

function RolePicker({value, onChange, legacy}) {
  const options = [['admin', 'Admin', 'Opens only the controls you switch on'], ['super_admin', 'Super admin', 'Opens everything and manages the team']]
  return <div className="ac-roles" role="radiogroup" aria-label="Role">{options.map(([key, label, help]) =>
    <button key={key} type="button" role="radio" aria-checked={value === key} className={value === key ? 'on' : ''} onClick={() => onChange(key)}><b>{label}</b><small>{help}</small></button>)}
    {legacy && <p className="ac-hint">This person has the older Data admin role. Choose a role above to replace it.</p>}</div>
}

function Controls({all, value, onChange, disabled}) {
  const set = (key, on) => {
    let next = on ? [...value, key] : value.filter(k => k !== key)
    if (key === 'refunds' && on && !next.includes('payments')) next = [...next, 'payments']     // a refund starts from a payment
    if (key === 'payments' && !on) next = next.filter(k => k !== 'refunds')
    onChange(next)
  }
  return <ul className="ac-controls">{all.map(p => <li key={p.key}><div><b>{p.label}</b><small>{p.help}</small></div>
    <Switch label={p.label} checked={value.includes(p.key)} disabled={disabled} onChange={on => set(p.key, on)}/></li>)}</ul>
}

function InviteLink({invite, email}) {
  if (!invite) return null
  return <div className="ac-invite" role="status"><b>{invite.emailed ? `We emailed ${email} a link to choose a password.` : 'Send this link so they can choose a password.'}</b>
    <div><input readOnly className="input" value={invite.link} aria-label="Password link" onFocus={e => e.target.select()}/><Button type="button" variant="secondary" icon={Copy} onClick={() => copyText(invite.link)}>Copy</Button></div>
    <small>Works once, for {invite.expires_hours} hours. Anyone with the link can set the password, so share it privately.</small></div>
}

export default function Team() {
  const [data, setData] = useState(null)
  const [openId, setOpenId] = useState(null)
  const [adding, setAdding] = useState(false)
  const [invite, setInvite] = useState(null)        // {id, email, link…}
  const load = () => api('/admin/staff').then(setData).catch(e => notify.error(e.message))
  useEffect(() => { load() }, [])
  if (!data) return <Loader label="Loading team"/>
  const open = data.staff.find(s => s.id === openId)

  return <Section title="Team and roles" lead="Who can open this console, and what each person can do." actions={<Button icon={Plus} onClick={() => setAdding(true)}>Add person</Button>}>
    <section className="ac-card ac-card-flush"><div className="ac-table-wrap"><table className="ac-table">
      <thead><tr><th>Person</th><th>Role</th><th>Can open</th><th>Last sign-in</th><th>Status</th></tr></thead>
      <tbody>{data.staff.map(s => {
        const last = signIn(s)
        return <tr key={s.id} onClick={() => setOpenId(s.id)} tabIndex={0} onKeyDown={e => e.key === 'Enter' && setOpenId(s.id)}>
          <td><b>{s.name || s.email}{s.is_you && ' (you)'}</b>{s.name && <small>{s.email}</small>}</td><td>{ROLE[s.role]}</td>
          <td>{s.role === 'super_admin' ? 'Everything' : `${s.permissions.length} of ${data.permissions.length} controls`}</td>
          <td>{last ? <><span title={dateTime(last.at)}>{timeAgo(last.at)}</span><small>{[last.device, last.location].filter(Boolean).join(' · ')}</small></> : 'Never'}</td>
          <td><StatusPill status={statusOf(s)}/></td></tr>
      })}</tbody></table></div></section>
    {open && <PersonDrawer key={open.id} person={open} all={data.permissions} invite={invite?.id === open.id ? invite : null} setInvite={setInvite} reload={load} onClose={() => { setOpenId(null); setInvite(null) }}/>}
    <AddPerson open={adding} all={data.permissions} defaults={data.defaults?.admin || []} onClose={() => setAdding(false)}
      onAdded={async person => { setAdding(false); setInvite({id: person.id, ...person.invite}); await load(); setOpenId(person.id) }}/>
  </Section>
}

function AddPerson({open, all, defaults, onClose, onAdded}) {
  const blank = {name: '', email: '', role: 'admin', permissions: defaults}
  const [form, setForm] = useState(blank)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { if (open) { setForm(blank); setError('') } }, [open])
  async function submit(e) {
    e.preventDefault(); setBusy(true); setError('')
    try { const person = await api('/admin/staff', {method: 'POST', body: form}); notify.success(`${person.name} added`); onAdded(person) }
    catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  return <Modal open={open} onClose={() => !busy && onClose()} title="Add person"><form className="ac-modal-form" onSubmit={submit}>
    <h2>Add person</h2><p>They get an email with a link to choose their own password. If they also use Namma College as a student with this email, that account stays separate.</p>
    <Field label="Name"><input required minLength={2} maxLength={120} autoFocus className="input" value={form.name} onChange={e => setForm({...form, name: e.target.value})}/></Field>
    <Field label="Work email"><input required type="email" className="input" value={form.email} onChange={e => setForm({...form, email: e.target.value})}/></Field>
    <RolePicker value={form.role} onChange={role => setForm({...form, role})}/>
    {form.role === 'admin' && <Controls all={all} value={form.permissions} onChange={permissions => setForm({...form, permissions})}/>}
    {error && <div className="ac-alert" role="alert">{error}</div>}
    <div className="ac-modal-acts"><Button type="button" variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" loading={busy}>Add and send link</Button></div>
  </form></Modal>
}

function PersonDrawer({person, all, invite, setInvite, reload, onClose}) {
  const [role, setRole] = useState(person.role)
  const [permissions, setPermissions] = useState(person.permissions)
  const [busy, setBusy] = useState('')
  const [confirmOff, setConfirmOff] = useState(false)
  const [devices, setDevices] = useState(null)
  useEffect(() => { api(`/admin/staff/${person.id}/sessions`, {silent: true}).then(r => setDevices(r.sessions)).catch(() => setDevices([])) }, [person.id])
  const endDevice = id => run(id, async () => setDevices((await api(`/admin/staff/${person.id}/sessions/${id}/end`, {method: 'POST', body: {}})).sessions), 'Device signed out')
  const changed = role !== person.role || (role !== 'super_admin' && [...permissions].sort().join() !== [...person.permissions].sort().join())
  const last = signIn(person)

  async function run(key, work, done) {
    setBusy(key)
    try { const r = await work(); if (done) notify.success(done); await reload(); return r } catch (e) { notify.error(e.message) } finally { setBusy('') }
  }
  const put = body => api('/admin/staff/' + person.id, {method: 'PUT', body})
  const save = () => run('save', () => put(role === 'super_admin' ? {role} : {role, permissions}), 'Access updated')
  const setActive = on => run('active', () => put({is_active: on}), on ? 'Account activated' : 'Account deactivated and signed out').then(() => setConfirmOff(false))
  const sendLink = () => run('link', async () => { const r = await api(`/admin/staff/${person.id}/invite`, {method: 'POST', body: {}}); setInvite({id: person.id, ...r}) })

  return <Drawer label="Person" title={person.name || person.email} badge={<StatusPill status={statusOf(person)}/>} onClose={onClose}>
    <div className="ac-drawer-body">
      <InviteLink invite={invite} email={person.email}/>
      <div className="ac-active-row"><div><b>Account active</b><small>{person.is_you ? "You can't switch off your own account." : 'Switching off signs them out of every device at once.'}</small></div>
        <Switch label="Account active" checked={person.is_active} disabled={person.is_you || busy === 'active'} onChange={on => (on ? setActive(true) : setConfirmOff(true))}/></div>

      <h4 className="ac-subhead">Role</h4>
      {person.is_you ? <p className="ac-hint">You are a super admin. Another super admin can change your role.</p> : <RolePicker value={role} onChange={setRole} legacy={person.role === 'data_admin'}/>}
      {!person.is_you && role !== 'super_admin' && <><h4 className="ac-subhead">Controls</h4><Controls all={all} value={permissions} onChange={setPermissions}/></>}
      {changed && <div className="ac-save"><Button variant="secondary" onClick={() => { setRole(person.role); setPermissions(person.permissions) }}>Undo</Button><Button loading={busy === 'save'} onClick={save}>Save changes</Button></div>}

      <h4 className="ac-subhead">Sign-in</h4>
      <Facts mono={['IP address']} rows={[['Email', person.email], ['Added', dateTime(person.created_at)], ['Last sign-in', last ? dateTime(last.at) : 'Never'], ['Device', last?.device], ['Location', last?.location], ['IP address', last?.ip]]}/>
      {!person.is_you && <div className="ac-drawer-acts">
        <Button variant="secondary" icon={Mail} loading={busy === 'link'} disabled={!person.is_active} onClick={sendLink}>{person.invited ? 'Send the link again' : 'Reset password'}</Button>
        {!person.invited && <Button variant="secondary" icon={LogOut} loading={busy === 'out'} onClick={() => run('out', () => api(`/admin/staff/${person.id}/sign-out`, {method: 'POST', body: {}}), 'Signed out of all devices').then(() => setDevices([]))}>Sign out everywhere</Button>}
      </div>}
      <h4 className="ac-subhead">Signed in now</h4>
      {devices?.length ? <DeviceList sessions={devices} onEnd={endDevice} busy={busy}/> : <p className="ac-hint">{devices ? 'Not signed in on any device.' : 'Loading…'}</p>}
    </div>
    <Modal open={confirmOff} onClose={() => setConfirmOff(false)} title="Deactivate account"><div className="ac-modal-form">
      <h2>Deactivate {person.name || person.email}?</h2><p>They are signed out at once and can't sign in again until you activate the account. Their history stays.</p>
      <div className="ac-modal-acts"><Button variant="secondary" onClick={() => setConfirmOff(false)}>Cancel</Button><Button loading={busy === 'active'} onClick={() => setActive(false)}>Deactivate</Button></div></div></Modal>
  </Drawer>
}
