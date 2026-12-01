
import React from 'react'
import {Link} from 'react-router-dom'
import {
 ArrowRight,GraduationCap,BrainCircuit,ChartNoAxesCombined,
 GitCompareArrows,FileText,ShieldCheck,Compass,BookOpen,
 BriefcaseBusiness,CheckCircle2,Database,LockKeyhole,Search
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
 return <><Header/><main className="eg-public">
  <div className="shell">
   <PageHeading
    eyebrow="ADMISSION AND CAREER INTELLIGENCE"
    title={<>Build your future.<br/><span>With greater clarity.</span></>}
    description="Engineering admission guidance and career exploration, built around your interests and real-world evidence."
   />

   <div className="eg-products">
    <ProductCard icon={GraduationCap}
     label="Paid personalized reports"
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

   <section className="eg-trust-grid" aria-label="Platform principles">
    {[
     [Database,'Evidence-led','Source-linked historical admission guidance'],
     [ShieldCheck,'Transparent','Clear limitations, without admission guarantees'],
     [Compass,'Student-first','Explore your interests before making decisions']
    ].map(([Icon,title,description])=>
     <article className="eg-trust-item" key={title}>
      <Icon size={23}/>
      <div><h3>{title}</h3><p>{description}</p></div>
     </article>)}
   </section>

   <section className="eg-cta">
    <div>
     <h2>Not sure where to begin?</h2>
     <p>Start with free career discovery or explore how admission guidance works.</p>
    </div>
    <Link className="btn btn-outline" to="/guide">
     Read the guide <ArrowRight size={17}/>
    </Link>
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
