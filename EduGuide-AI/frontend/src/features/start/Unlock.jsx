// The second and last screen: sign in with an email code, then pay. Both happen here, without pop-ups.
import React, {useEffect, useState} from 'react'
import {Link, Navigate, useNavigate, useParams, useSearchParams} from 'react-router-dom'
import {Check, ChevronLeft, LockKeyhole} from 'lucide-react'
import LoadingScreen from '../../components/LoadingScreen'
import {Button, Header, Loader, useAuth} from '../../components/UI'
import {api, formatRank} from '../../lib/api'
import {priceLabel, useConfig} from '../../lib/config'
import {branchInfo} from './branches'
import {clearDetails, loadDetails, payload, place, saveDetails} from './details'
import {payFor} from './pay'
import './start.css'

const GETS = ['Colleges grouped into Safer, Target and Reach for your rank', 'Last closing rank and expected cutoff for each one',
  'Your own ordered list, side-by-side compare and a PDF to keep']

function SignIn({email, setEmail, stage, code, setCode, demoCode, onChangeEmail}) {
  if (stage === 'email') return <div className="un-field">
    <label htmlFor="un-email">Email</label>
    <input id="un-email" className="input" type="email" autoComplete="email" inputMode="email" placeholder="you@gmail.com" value={email}
      onChange={e => setEmail(e.target.value)}/>
    <small>We send a 6-digit code to sign you in. Your report is saved to this email.</small>
  </div>
  return <div className="un-field">
    <label htmlFor="un-code">Code sent to {email}</label>
    <input id="un-code" className="input un-code" inputMode="numeric" autoComplete="one-time-code" autoFocus value={code}
      onChange={e => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}/>
    <small>{demoCode && <>Test code: <button type="button" className="un-link" onClick={() => setCode(demoCode)}>{demoCode}</button>. </>}
      <button type="button" className="un-link" onClick={onChangeEmail}>Change email</button></small>
  </div>
}

export default function Unlock() {
  const {id: savedId} = useParams()          // /checkout/:id reopens a report that was saved but not paid for
  const navigate = useNavigate()
  const {user, setUser, loading} = useAuth()
  const config = useConfig()
  const [details] = useState(loadDetails)
  const [legal, setLegal] = useState(null)
  const [agreed, setAgreed] = useState(false)
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [demoCode, setDemoCode] = useState('')
  const [stage, setStage] = useState('email')
  const [phone, setPhone] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => { api('/legal/documents', {silent: true}).then(setLegal).catch(e => setError(e.message)) }, [])
  if (!savedId && !details.branches.length) return <Navigate to="/predict" replace/>
  if (loading || !config) return <><Header simple/><main className="un"><Loader/></main></>

  const price = priceLabel(config)
  const simulated = config.payment_simulated
  const ready = Boolean(user) || stage === 'code'     // consent and phone matter only once payment is next

  async function pay(account) {
    let predictionId = savedId || (details.draft?.user === account.id ? details.draft.id : null)
    if (!predictionId) {
      predictionId = (await api('/predictions/simple/draft', {method: 'POST', body: payload(details)})).id
      details.draft = {id: predictionId, user: account.id}     // a second try reuses it
      saveDetails(details)
    }
    await api('/legal/acceptances', {method: 'POST', body: {
      prediction_id: predictionId, terms_version: legal.documents.terms.version, privacy_version: legal.documents.privacy.version,
      terms_accepted: true, disclaimer_ack: true, optional_email_opt_in: false, source_screen: 'unlock', locale: 'en-IN'}})
    const next = await payFor(predictionId, phone)
    if (next) { clearDetails(); navigate(next, {replace: true}) }
  }

  async function submit(e) {
    e.preventDefault()
    if (busy) return
    const problem = !user && stage === 'email' && !/^\S+@\S+\.\S+$/.test(email) ? 'Enter your email address.'
      : !user && stage === 'code' && code.length !== 6 ? 'Enter the 6-digit code from your email.'
        : ready && !simulated && !/^[6-9]\d{9}$/.test(phone) ? 'Enter a 10-digit mobile number. Cashfree needs it for the payment.'
          : ready && !agreed ? 'Tick the box to continue.'
            : ready && !legal?.documents ? 'The terms did not load. Refresh the page and try again.' : ''
    setError(problem)
    if (problem) return
    setBusy(true)
    try {
      if (user) return await pay(user)
      if (stage === 'email') {
        const sent = await api('/auth/otp/request', {method: 'POST', body: {email}})
        setDemoCode(sent.demo_code || ''); setStage('code')
        return
      }
      const signedIn = await api('/auth/otp/verify', {method: 'POST', body: {email, code}})
      setUser(signedIn.user)
      await pay(signedIn.user)
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }

  return <><Header simple/><main className="un" id="main">
    <form className="un-card" onSubmit={submit} noValidate>
      {!savedId && <Link className="un-back" to="/predict"><ChevronLeft size={18} aria-hidden="true"/>Change details</Link>}
      <h1>Your college report is ready to open.</h1>
      {savedId ? <p className="un-sub">Your details are saved. Pay once to open the report.</p> : <>
        <p className="un-sub">We found {(details.found || []).map((b, i) => <React.Fragment key={b.branch}>{i > 0 && ' and '}<b>{b.count} {b.count === 1 ? 'option' : 'options'}</b> in {branchInfo(b.branch).label}</React.Fragment>)} to weigh up for your rank.</p>
        <p className="un-line">{details.exam} rank {formatRank(details.rank)} · {details.category} · Round {details.round_no} · {place(details)}</p></>}
      <ul className="un-gets">{GETS.map(x => <li key={x}><Check size={18} aria-hidden="true"/>{x}</li>)}</ul>

        {user ? <p className="un-who">Signed in as <b>{user.email}</b></p>
          : <SignIn {...{email, setEmail, stage, code, setCode, demoCode}} onChangeEmail={() => { setStage('email'); setCode(''); setError('') }}/>}
        {ready && !simulated && <div className="un-field">
          <label htmlFor="un-phone">Mobile number</label>
          <input id="un-phone" className="input" inputMode="numeric" autoComplete="tel-national" maxLength={10} placeholder="10 digits" value={phone}
            onChange={e => setPhone(e.target.value.replace(/\D/g, '').slice(0, 10))}/></div>}
        {ready && <label className="un-agree">
          <input type="checkbox" checked={agreed} onChange={e => { setAgreed(e.target.checked); setError('') }}/>
          <span>I agree to the <Link to="/legal/terms" target="_blank">Terms</Link> and <Link to="/legal/privacy" target="_blank">Privacy Notice</Link>, and
            I understand this is guidance, <Link to="/legal/disclaimer" target="_blank">not a guaranteed seat</Link>.</span></label>}
        {error && <p className="sf-alert" role="alert">{error}</p>}
        <Button type="submit" size="lg" className="un-go" loading={busy} disabled={ready && !agreed} title={ready && !agreed ? 'Tick the box above to continue' : undefined}>
          {user ? `Pay ${price} and open` : stage === 'email' ? 'Email me a code' : `Verify and pay ${price}`}</Button>
        <p className="un-safe"><LockKeyhole size={14} aria-hidden="true"/>{simulated ? `${price}, once. Test mode: no money is taken.` : `${price}, once. Paid securely through Cashfree: UPI, cards or netbanking.`}</p>
    </form>
  </main>{busy && ready && <LoadingScreen title="Opening your report" steps={['Confirming your payment', 'Working out expected cutoffs', 'Grouping into Safer, Target and Reach', 'Almost there']} every={2200}/>}</>
}

export function PaymentReturn() {
  const [search] = useSearchParams()
  const navigate = useNavigate()
  const orderId = search.get('order_id')
  const [state, setState] = useState({checking: Boolean(orderId), message: orderId ? '' : 'This link has no order number.'})

  useEffect(() => {
    if (!orderId) return
    let timer, active = true, tries = 0
    const check = async () => {
      try {
        const r = await api('/payments/verify/' + encodeURIComponent(orderId), {method: 'POST', body: {}})
        if (!active) return
        if (r.status === 'PAID') { clearDetails(); navigate(r.report_status === 'paid' ? '/report/' + r.prediction_id : '/my-predictions', {replace: true}); return }
        if (++tries < 5) { timer = setTimeout(check, 2500); return }
        setState({checking: false, retry: r.prediction_id, message: 'If money left your account, your report appears in My reports within a few minutes.'})
      } catch (e) { if (active) setState({checking: false, message: e.message}) }
    }
    check()
    return () => { active = false; clearTimeout(timer) }
  }, [orderId, navigate])

  return <><Header simple/><main className="un" id="main"><div className="un-card un-center" role="status">
    {state.checking ? <><Loader label="Confirming your payment"/><p className="un-sub">Keep this page open. It takes a few seconds.</p></>
      : <><h1>We couldn't confirm the payment yet.</h1><p className="un-sub">{state.message}</p>
        <div className="un-acts">{state.retry && <Link className="btn btn-primary" to={'/checkout/' + state.retry}>Try again</Link>}
          <Link className="btn btn-outline" to="/my-predictions">My reports</Link></div></>}
  </div></main></>
}
