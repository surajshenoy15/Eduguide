// Opened from the "Copy code" button in the sign-in email. The code arrives after "#", which browsers never send to a server.
import React, {useEffect, useState} from 'react'
import {Link} from 'react-router-dom'
import {Check, Copy} from 'lucide-react'
import {Header} from '../components/UI'
import './legal.css'

export default function CopyCode() {
  const [code] = useState(() => (window.location.hash.slice(1).match(/^\d{4,8}$/) || [''])[0])
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try { await navigator.clipboard.writeText(code); setCopied(true) } catch { setCopied(false) }
  }
  useEffect(() => {
    history.replaceState(null, '', '/code')        // don't leave the code in the address bar or history
    if (code) copy()
  }, [])                                            // eslint-disable-line react-hooks/exhaustive-deps
  return <><Header simple/><main className="lg cc" id="main">
    {code ? <>
      <h1>Your sign-in code</h1>
      <p className="lg-meta">Paste it on the Namma College page where you asked for it. It expires 5 minutes after it was sent.</p>
      <div className="cc-box"><span aria-label={code.split('').join(' ')}>{code}</span>
        <button type="button" onClick={copy} className={copied ? 'done' : ''}>{copied ? <><Check size={18} aria-hidden="true"/>Copied</> : <><Copy size={18} aria-hidden="true"/>Copy code</>}</button></div>
      <p className="cc-tip" role="status">{copied ? 'Copied. Go back to the sign-in page and paste it.' : 'Tap Copy code, then paste it on the sign-in page.'}</p>
    </> : <><h1>No code here</h1><p className="lg-meta">Open the link from your latest sign-in email, or <Link to="/unlock">ask for a new code</Link>.</p></>}
  </main></>
}
