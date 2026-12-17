// A full-screen wait: an animated mark, the step being worked on, and a progress line.
// Steps advance on a timer, because the server doesn't report progress; the last one holds until done.
import React, {useEffect, useState} from 'react'
import {GraduationCap} from 'lucide-react'
import './loading-screen.css'

export default function LoadingScreen({title = 'One moment', steps = [], every = 1600, overlay = true}) {
  const [at, setAt] = useState(0)
  useEffect(() => {
    if (steps.length < 2) return
    const t = setInterval(() => setAt(i => Math.min(i + 1, steps.length - 1)), every)
    return () => clearInterval(t)
  }, [steps.length, every])
  useEffect(() => {
    if (!overlay) return
    document.body.classList.add('ls-locked')
    return () => document.body.classList.remove('ls-locked')
  }, [overlay])

  return <div className={'ls' + (overlay ? ' ls-overlay' : '')} role="status" aria-live="polite" aria-label={steps[at] || title}>
    <div className="ls-mark" aria-hidden="true">
      <svg viewBox="0 0 120 120">
        <circle className="ls-ring ls-r1" cx="60" cy="60" r="54"/>
        <circle className="ls-ring ls-r2" cx="60" cy="60" r="44"/>
        <circle className="ls-ring ls-r3" cx="60" cy="60" r="34"/>
      </svg>
      <span className="ls-core"><GraduationCap size={26} strokeWidth={2}/></span>
    </div>
    <p className="ls-title">{title}</p>
    {steps.length > 0 && <ol className="ls-steps">{steps.map((s, i) =>
      <li key={s} className={i < at ? 'done' : i === at ? 'now' : ''}><i aria-hidden="true"/>{s}</li>)}</ol>}
    <div className="ls-bar" aria-hidden="true"><span/></div>
  </div>
}
