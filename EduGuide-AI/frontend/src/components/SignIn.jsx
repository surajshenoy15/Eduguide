// Email and 6-digit code, for students who come back to a report they already have.
import React, {useState} from 'react'
import {Link} from 'react-router-dom'
import {api} from '../lib/api'
import {Button, useAuth} from './UI'
import '../features/start/start.css'

export default function SignIn({title = 'Sign in to see your reports'}) {
  const {setUser} = useAuth()
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [sent, setSent] = useState(null)          // the server's answer once a code is on its way
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(e) {
    e.preventDefault()
    const problem = !sent ? (/^\S+@\S+\.\S+$/.test(email) ? '' : 'Enter your email address.') : code.length === 6 ? '' : 'Enter the 6-digit code from your email.'
    setError(problem)
    if (problem || busy) return
    setBusy(true)
    try {
      if (!sent) setSent(await api('/auth/otp/request', {method: 'POST', body: {email}}))
      else setUser((await api('/auth/otp/verify', {method: 'POST', body: {email, code}})).user)
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }

  return <form className="un-card" onSubmit={submit} noValidate>
    <h2 className="si-title">{title}</h2>
    <p className="un-sub si-sub">Use the email you bought with. No password needed.</p>
    {!sent ? <div className="un-field"><label htmlFor="si-email">Email</label>
      <input id="si-email" className="input" type="email" autoComplete="email" placeholder="you@gmail.com" value={email} onChange={e => setEmail(e.target.value)}/></div>
      : <div className="un-field"><label htmlFor="si-code">Code sent to {email}</label>
        <input id="si-code" className="input un-code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} autoFocus value={code} onChange={e => setCode(e.target.value.replace(/\D/g, ''))}/>
        <small>{sent.demo_code && <>Test code: <button type="button" className="un-link" onClick={() => setCode(sent.demo_code)}>{sent.demo_code}</button>. </>}
          <button type="button" className="un-link" onClick={() => { setSent(null); setCode(''); setError('') }}>Change email</button></small></div>}
    {error && <p className="sf-alert" role="alert">{error}</p>}
    <Button type="submit" size="lg" className="un-go" loading={busy}>{sent ? 'Sign in' : 'Email me a code'}</Button>
    <p className="un-safe">No report yet? <Link to="/predict">Find your colleges</Link></p>
  </form>
}
