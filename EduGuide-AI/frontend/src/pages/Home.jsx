
import React from 'react'
import {Link} from 'react-router-dom'
import {
 ArrowRight,GraduationCap,BrainCircuit,ChartNoAxesCombined,
 GitCompareArrows,FileText,ShieldCheck,Compass,BookOpen,
 BriefcaseBusiness,CheckCircle2,Database,LockKeyhole,Search,Sparkles
} from 'lucide-react'
import {Header,Footer} from '../components/UI'
import {ProductCard,PageHeading,Panel} from '../components/DesignSystem'

const collegeFeatures=[
 {icon:ChartNoAxesCombined,text:'Historical cutoff and forecasting intelligence'},
 {icon:Search,text:'Personalized college and branch recommendations'},
 {icon:GitCompareArrows,text:'College shortlist and comparison'},
 {icon:FileText,text:'Downloadable personalized admission report'}
]

const careerFeatures=[
 {icon:Compass,text:'Engineering branch and career discovery'},
 {icon:BookOpen,text:'Academic and technology research'},
 {icon:BriefcaseBusiness,text:'Industry and hiring intelligence'},
 {icon:BrainCircuit,text:'Engineering jobs, internships and technology news'}
]

export default function Home(){
 return <><Header/><main className="eg-public eg-home">
  <section className="eg-hero">
   <div className="eg-hero-bg" aria-hidden="true"/>
   <div className="shell eg-hero-grid">
    <div className="eg-hero-copy">
     <span className="eg-pill"><span className="eg-pill-dot" aria-hidden="true"/> KCET &amp; COMEDK guidance · Career discovery</span>
     <h1>Build your future<br/><span>with greater clarity.</span></h1>
     <p className="eg-hero-lead">Engineering admission guidance and career exploration, built around your rank,
      your interests and real-world evidence.</p>
     <div className="eg-hero-actions">
      <Link className="btn btn-primary btn-lg" to="/predict">Find my colleges <ArrowRight size={18}/></Link>
      <Link className="btn btn-outline btn-lg" to="/career-intelligence">Explore careers free</Link>
     </div>
     <div className="eg-hero-meta">
      <span><CheckCircle2 size={16}/> No login to explore</span>
      <span><CheckCircle2 size={16}/> ₹49 personalised report</span>
      <span><CheckCircle2 size={16}/> Source-linked evidence</span>
     </div>
    </div>

    <div className="eg-hero-visual" aria-hidden="true">
     <div className="eg-mock">
      <div className="eg-mock-head">
       <div><small>Personalised report</small><strong>KCET · GM · CSE</strong></div>
       <span className="eg-mock-chip">Historical fit</span>
      </div>
      {[
       ['Safer','safer','Computer Science & Engg.',92],
       ['Target','target','Information Science',71],
       ['Reach','reach','AI & Machine Learning',48]
      ].map(([fit,cls,branch,w])=><div className="eg-mock-row" key={fit}>
       <span className={'eg-fit eg-fit-'+cls}>{fit}</span>
       <div className="eg-mock-line"><b>{branch}</b><i><em style={{width:w+'%'}}/></i></div>
      </div>)}
      <div className="eg-mock-foot"><FileText size={15}/> PDF report · compare &amp; shortlist</div>
     </div>
     <div className="eg-float eg-float-a"><ShieldCheck size={17}/><div><b>Transparent</b><small>No admission guarantees</small></div></div>
     <div className="eg-float eg-float-b"><BrainCircuit size={17}/><div><b>Career Intelligence</b><small>Free for everyone</small></div></div>
    </div>
   </div>
  </section>

  <div className="shell">
   <section className="eg-stats" aria-label="Highlights">
    {[['2','Entrance exams covered','KCET and COMEDK'],['3','Fit levels explained','Safer · Target · Reach'],['₹49','Per personalised report','Reopen anytime, free'],['100%','Free career discovery','No sign-up required']]
     .map(([n,l,d])=><div className="eg-stat" key={l}><strong>{n}</strong><span>{l}</span><small>{d}</small></div>)}
   </section>

   <section className="eg-section-head">
    <span className="eyebrow">Two ways to plan</span>
    <h2>Everything you need to choose with confidence</h2>
    <p>Start with free career discovery, or unlock a personalised admission report for your exact rank.</p>
   </section>

   <div className="eg-products">
    <ProductCard icon={GraduationCap}
     label="Paid personalised reports"
     title="College Intelligence"
     description="Discover suitable engineering colleges and programmes using your KCET or COMEDK rank."
     features={collegeFeatures}
     to="/college-intelligence"
     action="Explore colleges" primary
    />
    <ProductCard icon={BrainCircuit}
     label="Free for everyone"
     title="Career Intelligence"
     description="Explore engineering pathways, technology developments and career opportunities."
     features={careerFeatures}
     to="/career-intelligence"
     action="Explore careers"
    />
   </div>

   <section className="eg-section-head">
    <span className="eyebrow">How it works</span>
    <h2>From rank to shortlist in minutes</h2>
   </section>
   <div className="eg-how">
    {[
     [Search,'Enter your rank','Choose KCET or COMEDK, then add your exact rank and category.'],
     [Compass,'Set preferences','Pick the branches and locations that interest you.'],
     [LockKeyhole,'Unlock securely','Verify your email with a one-time code and pay ₹49.'],
     [GitCompareArrows,'Compare & decide','Review Safer, Target and Reach options and download the PDF.']
    ].map(([Icon,title,description],i)=><article className="eg-how-card" key={title}>
     <span className="eg-how-num">{String(i+1).padStart(2,'0')}</span>
     <div className="eg-icon-tile small"><Icon size={20}/></div>
     <h3>{title}</h3><p>{description}</p>
    </article>)}
   </div>

   <section className="eg-trust-grid" aria-label="Platform principles">
    {[
     [Database,'Evidence-led','Source-linked historical admission guidance'],
     [ShieldCheck,'Transparent','Clear limitations, without admission guarantees'],
     [Compass,'Student-first','Explore your interests before making decisions']
    ].map(([Icon,title,description])=>
     <article className="eg-trust-item" key={title}>
      <div className="eg-icon-tile small"><Icon size={21}/></div>
      <div><h3>{title}</h3><p>{description}</p></div>
     </article>)}
   </section>

   <section className="eg-cta eg-cta-dark">
    <div>
     <h2>Not sure where to begin?</h2>
     <p>Ask our AI assistant anything, start with free career discovery, or read the guide.</p>
    </div>
    <div className="eg-cta-actions">
     <Link className="btn btn-light" to="/guide">Read the guide <BookOpen size={17}/></Link>
     <Link className="btn btn-primary" to="/predict">Get started <ArrowRight size={17}/></Link>
    </div>
   </section>

   <p className="eg-legal-note">
    EduGuide provides independent guidance, not official seat allotment.
    {' '}<Link to="/legal/disclaimer">Important admission disclaimer</Link>.
   </p>
  </div>
 </main><Footer/></>
}

export function CollegeLanding(){
 return <><Header/><main className="eg-public">
  <div className="shell">
   <PageHeading
    eyebrow="COLLEGE INTELLIGENCE"
    title={<>Find the right college.<br/><span>Understand your options.</span></>}
    description="Personalized KCET and COMEDK admission guidance using historical cutoffs, your exact rank and preferred engineering branch."
   >
    <Link className="btn btn-primary btn-lg" to="/predict">
     Start my prediction <ArrowRight size={18}/>
    </Link>
   </PageHeading>

   <div className="eg-two-column">
    <Panel icon={GraduationCap} title="Your admission journey"
     description="Start exploring before signing in or purchasing a report.">
     <div className="eg-steps">
      {[
       ['01','Enter examination details','Choose your examination and enter your exact rank.'],
       ['02','Choose your preferences','Select your reservation category and engineering branch.'],
       ['03','Review and unlock','Review your details, verify your email and purchase the report.'],
       ['04','Explore recommendations','Compare programmes and download your personalized report.']
      ].map(([number,title,description])=>
       <div className="eg-step" key={number}>
        <span>{number}</span>
        <div><h3>{title}</h3><p>{description}</p></div>
       </div>)}
     </div>
    </Panel>

    <Panel icon={FileText} title="Your personalized report"
     description="A detailed guide based on available evidence.">
     <div className="eg-feature-list">
      {collegeFeatures.map(({icon:Icon,text})=>
       <div className="eg-feature" key={text}>
        <Icon size={20}/>{text}
       </div>)}
      <div className="eg-feature">
       <CheckCircle2 size={20}/>Access previously purchased reports
      </div>
     </div>
     <div className="info-inline">
      <LockKeyhole size={18}/>
      Personalized college reports require payment.
      Career Intelligence remains free.
     </div>
    </Panel>
   </div>

   <section className="eg-cta">
    <div><h2>Ready to get started?</h2>
     <p>Enter your preferences and check available admission evidence.</p></div>
    <Link className="btn btn-primary" to="/predict">
     Find my colleges <ArrowRight size={17}/>
    </Link>
   </section>

   <p className="eg-legal-note">
    Historical comparisons and experimental estimates do not guarantee admission.
    {' '}<Link to="/legal/disclaimer">Read the disclaimer</Link>.
   </p>
  </div>
 </main><Footer/></>
}
