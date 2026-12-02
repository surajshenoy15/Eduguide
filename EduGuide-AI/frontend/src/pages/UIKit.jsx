import React, {useState} from 'react'
import {ArrowRight, Check, Download, Info, Search} from 'lucide-react'
import {Header, Button, Field, Modal, notify, Skeleton, Stepper} from '../components/UI'
import {BrandLoader, CountUp} from '../components/Motion'

const PALETTES = [
  ['Pine', 'Primary actions, brand, success', [['50', '#ecf5f1'], ['100', '#d3e8de'], ['300', '#73b296'], ['500', '#1f7a5a'], ['600', '#146448'], ['700', '#0f4f3a'], ['900', '#072a1f']]],
  ['Saffron', 'Accent, highlights, "reach" options', [['50', '#fdf5e7'], ['100', '#fae6c2'], ['300', '#f2b85c'], ['500', '#e08e1b'], ['700', '#9f5f08']]],
  ['Stone', 'Warm neutrals: text, lines, surfaces', [['0', '#ffffff'], ['50', '#f7f6f2'], ['200', '#e4e1d8'], ['400', '#a29d90'], ['600', '#5d594f'], ['900', '#1b1a16']]],
  ['Signals', 'Information, warning, error', [['Cobalt', '#2f5c9e'], ['Warning', '#a35f00'], ['Error', '#b42318'], ['Plum', '#7a4e8c']]],
]

const TYPE = [
  ['Display', 'Fraunces 600', 'var(--font-display)', 40, 'Find your ideal college.'],
  ['Heading', 'Inter 650', 'var(--font-ui)', 24, 'Career opportunities and research'],
  ['Body', 'Inter 400 · 15/1.6', 'var(--font-ui)', 15, 'Evidence-led guidance built around your rank, interests and real data.'],
  ['Data', 'JetBrains Mono 500', 'var(--font-mono)', 13, 'POST /api/v1/assistant/chat → 200 · 842 ms'],
]

const MOTION = [
  ['Fast · 120 ms', 'Hover colour, press feedback'],
  ['Medium · 220 ms', 'Focus rings, cards lifting, menus'],
  ['Slow · 420 ms', 'Page transitions, drawers, reveals'],
  ['Easing', 'cubic-bezier(.2,.8,.2,1): quick start, soft landing'],
]

export default function UIKit() {
  const [modal, setModal] = useState(false), [exam, setExam] = useState('KCET'), [count, setCount] = useState(1284)
  return <><Header simple/><main className="shell kit-page ds-kit">
    <span className="eyebrow">EduGuide design system · v4</span>
    <h1>Pine &amp; Saffron on paper.</h1>
    <p className="kit-intro">A calm, editorial system for admission decisions: warm paper neutrals, one confident green for action,
      a saffron accent used sparingly, serif display type for voice and Inter for everything you read or operate.</p>

    <section className="ds-kit-section">
      <h2>Colour</h2>
      {PALETTES.map(([name, use, swatches]) => <div className="ds-kit-palette" key={name}>
        <div><b>{name}</b><small>{use}</small></div>
        <div className="ds-kit-swatches">{swatches.map(([step, hex]) => <div key={step} className="ds-kit-swatch" onClick={() => { navigator.clipboard?.writeText(hex); notify.success(`${hex} copied`) }}>
          <span style={{background: hex}}/><b>{step}</b><code>{hex}</code></div>)}</div>
      </div>)}
    </section>

    <section className="ds-kit-section">
      <h2>Typography</h2>
      {TYPE.map(([role, spec, font, size, sample]) => <div className="ds-kit-type" key={role}>
        <div><b>{role}</b><small>{spec}</small></div><p style={{fontFamily: font, fontSize: size}}>{sample}</p></div>)}
    </section>

    <section className="ds-kit-section">
      <h2>Actions &amp; feedback</h2>
      <div className="kit-row">
        <Button onClick={() => notify.success('Preferences saved')}>Primary action <ArrowRight size={16}/></Button>
        <Button variant="secondary" icon={Download} onClick={() => notify.info('Report downloaded')}>Secondary</Button>
        <Button variant="secondary" onClick={() => setModal(true)}>Open dialog</Button>
        <Button loading>Saving</Button>
        <Button disabled>Disabled</Button>
      </div>
      <div className="kit-row">
        <span className="status-chip paid">Paid</span><span className="status-chip pending">Pending review</span>
        <span className="fit-badge fit-good">Safer</span><span className="fit-badge fit-mid">Target</span><span className="fit-badge fit-low">Reach</span>
        <Button variant="secondary" onClick={() => notify.error('Something went wrong. Try again.')}>Error toast</Button>
      </div>
    </section>

    <section className="ds-kit-section">
      <h2>Inputs</h2>
      <div className="kit-form">
        <Field label="Email address" hint="Focus ring uses Pine at 22%"><input className="input" placeholder="you@example.com"/></Field>
        <Field label="Entrance exam"><div className="segmented">{['KCET', 'COMEDK'].map(x => <button className={exam === x ? 'selected' : ''} onClick={() => setExam(x)} key={x}>{exam === x && <Check size={15}/>} {x}</button>)}</div></Field>
        <Field label="Search"><div className="search-box"><Search size={18}/><input placeholder="Search colleges"/></div></Field>
      </div>
    </section>

    <section className="ds-kit-section">
      <h2>Loading &amp; motion</h2>
      <div className="ds-kit-motion">
        <div className="ds-kit-demo"><BrandLoader/><small>Brand loader</small></div>
        <div className="ds-kit-demo"><span className="btn btn-primary" style={{pointerEvents: 'none'}}><BrandLoader small/> Saving</span><small>Inline loader</small></div>
        <div className="ds-kit-demo" onClick={() => setCount(c => c + 1000)}><strong className="ds-kit-count"><CountUp value={count}/></strong><small>Count-up (click)</small></div>
        <div className="ds-kit-demo"><div style={{width: '100%'}}><Skeleton/></div><small>Skeleton shimmer</small></div>
      </div>
      <ul className="ds-kit-list">{MOTION.map(([k, v]) => <li key={k}><b>{k}</b><span>{v}</span></li>)}</ul>
      <p className="kit-intro"><Info size={14}/> Pages fade up on navigation, a Pine→Saffron progress bar tracks loading, buttons ripple on press,
        sections reveal on scroll and a soft ring follows the pointer on desktop. All motion is disabled for people who prefer reduced motion.</p>
      <Stepper step={1}/>
    </section>

    <Modal open={modal} onClose={() => setModal(false)} title="Example dialog"><div className="ac-modal-form">
      <h2>Clear, quiet dialogs.</h2><p>Escape closes, focus stays inside, one primary action.</p>
      <Button className="w-full" onClick={() => { setModal(false); notify.success('Confirmed') }}>Looks good</Button>
    </div></Modal>
  </main></>
}
