import React, {useEffect, useState} from 'react'
import {Link, useNavigate} from 'react-router-dom'
import {ChevronRight} from 'lucide-react'
import {Button, Footer, Header, Skeleton, notify, useAuth} from '../components/UI'
import {api, formatDate, formatRank} from '../lib/api'
import MyDevices from '../components/Devices'
import SignIn from '../components/SignIn'
import './reports.css'

const STATUS = {paid: 'Ready', paid_pending_report: 'Paid, being prepared', refunded: 'Refunded'}

export function MyPredictions() {
  const {user, loading} = useAuth()
  const navigate = useNavigate()
  const [items, setItems] = useState(null)
  const [error, setError] = useState('')
  const [retrying, setRetrying] = useState('')
  const load = () => { setError(''); return api('/predictions').then(setItems).catch(e => setError(e.message)) }
  useEffect(() => { if (user) load() }, [user])

  async function retry(id) {
    if (retrying) return
    setRetrying(id)
    try {
      const result = await api('/payments/retry-report/' + encodeURIComponent(id), {method: 'POST', body: {}})
      if (result.report_status === 'paid') return navigate('/report/' + id)
      notify.info('Still being prepared. Your payment is safe.')
      await load()
    } catch (e) { notify.error(e.message) } finally { setRetrying('') }
  }

  const empty = (title, text) => <div className="mr-empty"><h2>{title}</h2><p>{text}</p><Link className="btn btn-primary" to="/predict">Find my colleges</Link></div>
  let body
  if (loading || (user && !items && !error)) body = <Skeleton/>
  else if (!user) body = <SignIn/>
  else if (error) body = <div className="mr-empty" role="alert"><h2>We couldn't load your reports</h2><p>{error}</p><Button onClick={load}>Try again</Button></div>
  else if (!items.length) body = empty('No reports yet', 'Enter your rank and your first report will be saved here.')
  else body = <ul className="mr-list">{items.map(x => {
    const open = x.status === 'paid'
    return <li key={x.id}>
      <div className="mr-main"><b>{x.exam} rank {formatRank(x.rank)}</b><span>{x.category} · Round {x.round_no} · {formatDate(x.date)}</span></div>
      <span className={'mr-status' + (open ? ' on' : '')}>{STATUS[x.status] || 'Not paid yet'}</span>
      {open ? <Link className="btn btn-primary btn-sm" to={'/report/' + x.id}>Open<ChevronRight size={15} aria-hidden="true"/></Link>
        : x.status === 'paid_pending_report' ? <Button size="sm" variant="outline" loading={retrying === x.id} onClick={() => retry(x.id)}>Check again</Button>
          : x.status === 'refunded' ? <span/>
            : <Link className="btn btn-outline btn-sm" to={'/checkout/' + x.id}>Continue<ChevronRight size={15} aria-hidden="true"/></Link>}
    </li>
  })}</ul>

  return <><Header/><main className="mr" id="main"><h1>My reports</h1>{body}{user && <MyDevices/>}</main><Footer/></>
}
