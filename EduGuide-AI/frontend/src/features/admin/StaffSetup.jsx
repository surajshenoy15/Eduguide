// New staff choose their own password here. The one-time token sits after '#', so it never reaches a server log.
import React, {useEffect, useState} from 'react'
import {Link, useNavigate} from 'react-router-dom'
import {AlertTriangle} from 'lucide-react'
import {Brand, Button, Field, Loader} from '../../components/UI'
import {api} from '../../lib/api'

export default function StaffSetup() {
  const navigate = useNavigate()
  const [token] = useState(() => window.location.hash.slice(1))
  const [person, setPerson] = useState(null)
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [invalid, setInvalid] = useState('')
  useEffect(() => {
    window.history.replaceState(null, '', window.location.pathname)
    if (!token) return setInvalid('This link is incomplete. Open it again from your email.')
    api('/auth/admin/setup/check', {method: 'POST', body: {token}}).then(setPerson).catch(e => setInvalid(e.message))
  }, [token])

  async function submit(e) {
    e.preventDefault()
    if (password.length < 10) return setError('Use at least 10 characters.')
    if (password !== again) return setError('The two passwords are different.')
    setBusy(true); setError('')
    try { await api('/auth/admin/setup', {method: 'POST', body: {token, password}}); navigate('/admin', {replace: true}) }
    catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  return <main className="ac-login-main ac-setup">
    <Brand/>
    <form className="ac-login-card" onSubmit={submit}>
      {invalid ? <><h1>This link doesn't work</h1><p>{invalid}</p><p>Ask a super admin to send you a new one.</p><Link className="btn btn-outline" to="/admin/login">Go to sign in</Link></>
        : !person ? <Loader label="Checking your link"/> : <>
          <h1>Choose a password</h1><p>For {person.email}. You'll use it to sign in to the console.</p>
          {error && <div className="ac-alert" role="alert"><AlertTriangle size={16}/>{error}</div>}
          <input type="email" autoComplete="username" value={person.email} readOnly hidden/>
          <Field label="New password" hint="At least 10 characters"><input required autoFocus type="password" autoComplete="new-password" className="input" value={password} onChange={e => setPassword(e.target.value)}/></Field>
          <Field label="Same password again"><input required type="password" autoComplete="new-password" className="input" value={again} onChange={e => setAgain(e.target.value)}/></Field>
          <Button type="submit" loading={busy} className="w-full">Save and open the console</Button></>}
    </form>
  </main>
}
