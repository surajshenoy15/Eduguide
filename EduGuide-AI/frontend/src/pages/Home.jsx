import React from 'react'
import {Link} from 'react-router-dom'
import {BookOpen, Check, ChevronRight, LockKeyhole, ShieldCheck} from 'lucide-react'
import {Footer, Header} from '../components/UI'
import StartForm from '../features/start/StartForm'
import {priceLabel, useConfig} from '../lib/config'
import './home.css'

const PACK = [
  ['Your colleges', 'Grouped into Safer, Target and Reach for your rank, with the last closing rank and our expected cutoff.'],
  ['Your own list', 'Add the ones you like, put them in order and save the list as a PDF for option entry.'],
  ['Compare', 'Two or three colleges side by side, so the differences are easy to see.'],
  ['Ask anything', 'The Namma College assistant answers questions about colleges, branches and counselling.'],
]
const GETS = ['Colleges that fit your exam, rank, category, round, branch and city', 'Safer, Target and Reach groups, so you know where you stand',
  'Last closing rank and expected cutoff for each college', 'Your own ordered list, compare and a PDF to download or email',
  'Saved in My reports, so you can come back any time']

function ExampleRow({name, branch, rank, fit}) {
  return <li className="ex-row"><div><b>{name}</b><span>{branch}</span></div>
    <div className="ex-rank"><b>{rank}</b><small>Round 1 closing</small><em>{fit}</em></div></li>
}
const toForm = e => { e.preventDefault(); window.scrollTo({top: 0, behavior: 'smooth'}); document.getElementById('sf-rank')?.focus({preventScroll: true}) }

export default function Home() {
  const price = priceLabel(useConfig())
  return <><Header/><main className="hv" id="main">
    <section className="ap-hero ap-hero-search" aria-labelledby="hv-title">
      <h1 id="hv-title">Find the colleges your rank can reach.</h1>
      <p className="ap-sub">KCET and COMEDK, checked against real closing ranks. It takes a minute.</p>
      <StartForm/>
    </section>

    <section className="ap-section ap-proof" aria-labelledby="hv-proof">
      <div className="ap-proof-copy">
        <h2 id="hv-proof">Know where you stand before you choose.</h2>
        <p>For each college you see where it closed last year, where we expect it to close next, and how your rank compares.</p>
        <Link className="ap-link" to="/college-intelligence">What's in the report<ChevronRight size={17} aria-hidden="true"/></Link>
      </div>
      <div className="ap-proof-art">
        <p className="ex-label">Example for rank 18,000, with made-up colleges</p>
        <ul className="ex-list">
          <ExampleRow name="Example Institute of Technology" branch="Computer Science" rank="21,060" fit="Safer"/>
          <ExampleRow name="Sample College of Engineering" branch="Computer Science" rank="18,420" fit="Target"/>
          <ExampleRow name="Demo University" branch="Computer Science" rank="16,905" fit="Reach"/>
        </ul>
      </div>
    </section>

    <section className="ap-section ap-pack" aria-labelledby="hv-pack">
      <h2 id="hv-pack">One report. Everything you need to decide.</h2>
      <p className="ap-pack-sub">{price ? `${price}, once. No subscription.` : 'Pay once. No subscription.'}</p>
      <ol className="ap-pack-grid">{PACK.map(([title, text]) => <li key={title}><b>{title}</b><span>{text}</span></li>)}</ol>
      <a className="ap-link" href="#hv-title" onClick={toForm}>Start with your rank<ChevronRight size={17} aria-hidden="true"/></a>
    </section>

    <section className="ap-section ap-section-white" aria-labelledby="hv-how">
      <h2 id="hv-how">Two steps. About a minute.</h2>
      <ol className="ap-steps ap-steps-2">
        <li><b>Enter your rank</b><span>Add your category, branch and, if you like, the cities you prefer. No sign-in.</span></li>
        <li><b>Open your report</b><span>Sign in with an email code{price ? ` and pay ${price}` : ' and pay once'}. Your report opens straight away.</span></li>
      </ol>
    </section>

    <section className="ap-section ap-trust" aria-label="What you can rely on">
      <div><ShieldCheck size={28} aria-hidden="true"/><b>Honest about chances</b><p>Closing ranks are past results. KEA and COMEDK decide the seats.</p></div>
      <div><BookOpen size={28} aria-hidden="true"/><b>Numbers you can check</b><p>Every closing rank shows its year and round.</p></div>
      <div><LockKeyhole size={28} aria-hidden="true"/><b>Your details stay yours</b><p>We ask for an email only when you buy. <Link to="/legal/privacy">Privacy Notice</Link></p></div>
    </section>
    <p className="ap-legal">Namma College is independent guidance, not an official counselling authority. <Link to="/legal/disclaimer">Admission disclaimer</Link></p>
  </main><Footer/></>
}

export function CollegeLanding() {
  const price = priceLabel(useConfig())
  return <><Header/><main className="hv" id="main">
    <section className="ap-hero ap-hero-search" aria-labelledby="cl-title">
      <h1 id="cl-title">Your college report.</h1>
      <p className="ap-sub">{price ? `${price}, once. ` : ''}The KCET or COMEDK colleges that fit your rank, branch and city.</p>
      <StartForm/>
    </section>
    <section className="hv-how shell" aria-labelledby="cl-get">
      <h2 id="cl-get">What you get</h2>
      <ul className="hv-list">{GETS.map(x => <li key={x}><Check size={16} aria-hidden="true"/><span>{x}</span></li>)}</ul>
      <p className="hv-note">You're never charged twice for the same report.</p>
    </section>
    <p className="hv-legal shell">Past closing ranks and estimates do not guarantee admission. <Link to="/legal/disclaimer">Read the disclaimer</Link>.</p>
  </main><Footer/></>
}
