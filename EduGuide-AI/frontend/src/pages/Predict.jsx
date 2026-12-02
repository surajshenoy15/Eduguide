
import React,{useEffect,useState} from 'react'
import {Link,useNavigate} from 'react-router-dom'
import {
 GraduationCap,Hash,Users,BookOpen,ArrowRight,
 ArrowLeft,Check,ShieldCheck,LockKeyhole,Info,Mail,MapPin
} from 'lucide-react'
import {
 Header,Button,Modal,SecureNote,notify,useAuth
} from '../components/UI'
import {StatePanel} from '../components/DesignSystem'
import {api,formatRank,validRank,rupees} from '../lib/api'

const initial={
 exam:'KCET',
 rank:'',
 category:'',
 branch:'',
 round_no:1,
 locations:[]
}

const FALLBACK_CITIES=['Bengaluru','Mysuru','Mangaluru','Belagavi','Hubballi','Dharwad','Tumakuru','Davangere','Shivamogga','Hassan','Mandya','Udupi']

export default function Predict(){

 const navigate=useNavigate()
 const {user,setUser}=useAuth()

 const [form,setForm]=useState({...initial})
 const [cities,setCities]=useState(FALLBACK_CITIES)
 const [showAllCities,setShowAllCities]=useState(false)

 useEffect(()=>{
  api('/predictions/simple/locations')
   .then(value=>{if(value?.locations?.length)setCities(value.locations)})
   .catch(()=>{})
 },[])

 function toggleCity(city){
  setForm(old=>{
   const has=old.locations.includes(city)
   if(!has&&old.locations.length>=5){
    notify.info('Choose up to 5 preferred locations')
    return old
   }
   return {...old,locations:has?old.locations.filter(x=>x!==city):[...old.locations,city]}
  })
 }
 const [categories,setCategories]=useState([])
 const [historicalCategories,setHistoricalCategories]=useState([])
 const [categoryNotice,setCategoryNotice]=useState('')
 const [coverageInfo,setCoverageInfo]=useState(null)
 const [branches,setBranches]=useState([])
 const [optionsLoading,setOptionsLoading]=useState(true)
 const [optionsError,setOptionsError]=useState('')
 const [reload,setReload]=useState(0)

 const [legal,setLegal]=useState(null)
 const [config,setConfig]=useState(null)
 const [review,setReview]=useState(false)
 const [terms,setTerms]=useState(false)
 const [disclaimer,setDisclaimer]=useState(false)
 const [optIn,setOptIn]=useState(false)

 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')
 const [authOpen,setAuthOpen]=useState(false)
 const [email,setEmail]=useState('')
 const [code,setCode]=useState('')
 const [demoCode,setDemoCode]=useState('')
 const [otpStage,setOtpStage]=useState('email')

 useEffect(()=>{
  api('/legal/documents').then(setLegal)
   .catch(e=>setError(e.message))
  api('/config/public').then(setConfig)
   .catch(e=>setError(e.message))
 },[])

 useEffect(()=>{
  let active=true

  setCategories([])
  setBranches([])
  setOptionsLoading(true)
  setOptionsError('')

  api('/predictions/simple/options?exam='+form.exam)
   .then(value=>{
    if(!active)return
    setCategories(value.categories||[])
    setHistoricalCategories(value.historical_categories||[])
   })
   .catch(e=>{if(active)setOptionsError(e.message)})
   .finally(()=>{if(active)setOptionsLoading(false)})

  return ()=>{active=false}
 },[form.exam,reload])

 useEffect(()=>{
  if(!form.category)return

  let active=true

  setBranches([])
  setOptionsLoading(true)
  setOptionsError('')

  api('/predictions/simple/options?exam='+form.exam+
   '&category='+encodeURIComponent(form.category)+
   '&round_no='+form.round_no)
   .then(value=>{
    if(active){
     setBranches(value.branches||[])
     setCategoryNotice(value.category_notice||'')
    }
   })
   .catch(e=>{if(active)setOptionsError(e.message)})
   .finally(()=>{if(active)setOptionsLoading(false)})

  return ()=>{active=false}
 },[form.exam,form.category,form.round_no,reload])

 const price=config?.price_inr

 const update=(key,value)=>{
  setError('')
  setCategoryNotice('')
  setCoverageInfo(null)
  setReview(false)
  setTerms(false)
  setDisclaimer(false)

  setForm(old=>{
   if(key==='exam'){
    return {...old,exam:value,category:'',branch:''}
   }
   if(key==='category'){
    return {...old,category:value,branch:''}
   }
   if(key==='round_no'){
    return {...old,round_no:Number(value),branch:''}
   }
   return {...old,[key]:value}
  })
 }

 const valid=
  validRank(form.rank,form.exam)&&
  categories.includes(form.category)&&
  branches.some(item=>item.value===form.branch)&&
  !optionsLoading&&!optionsError

 const payload=()=>({
  exam:form.exam,
  rank:String(form.rank),
  category:form.category,
  branch:form.branch,
  round_no:form.round_no,
  location:form.locations.length?form.locations.join(', '):'Any'
 })

 async function reviewDetails(event){

  event.preventDefault()

  if(!valid||busy)return

  setBusy(true)
  setError('')

  try{

   const coverage=await api('/predictions/simple/coverage',{
    method:'POST',
    body:payload()
   })

   if(!coverage.can_continue){
    throw Error(
     coverage.notice||
     'No usable admission evidence matches these details.'
    )
   }

   setCoverageInfo(coverage)
   setReview(true)

  }catch(e){
   setError(e.message)
  }finally{
   setBusy(false)
  }
 }

 async function createDraft(){

  if(!terms||!disclaimer||
   !legal?.documents?.terms||
   !legal?.documents?.privacy){
   throw Error('Accept both required acknowledgments.')
  }

  const draft=await api('/predictions/simple/draft',{
   method:'POST',
   body:payload()
  })

  await api('/legal/acceptances',{
   method:'POST',
   body:{
    prediction_id:draft.id,
    terms_version:legal.documents.terms.version,
    privacy_version:legal.documents.privacy.version,
    terms_accepted:true,
    disclaimer_ack:true,
    optional_email_opt_in:optIn,
    source_screen:'predict/review',
    locale:'en-IN'
   }
  })

  sessionStorage.setItem(
   'eduguide_pending_prediction',draft.id
  )

  navigate('/checkout/'+draft.id)
 }

 async function begin(){

  if(busy||!valid||!review||
   !terms||!disclaimer)return

  if(!user){
   setError('')
   setAuthOpen(true)
   setOtpStage('email')
   return
  }

  setBusy(true)
  setError('')

  try{
   await createDraft()
  }catch(e){
   setError(e.message)
  }finally{
   setBusy(false)
  }
 }

 async function verifyEmail(event){

  event.preventDefault()

  if(busy)return

  setBusy(true)
  setError('')

  try{

   if(otpStage==='email'){

    const result=await api('/auth/otp/request',{
     method:'POST',body:{email}
    })

    setDemoCode(result.demo_code||'')
    setOtpStage('code')

   }else{

    const result=await api('/auth/otp/verify',{
     method:'POST',
     body:{email,code}
    })

    setUser(result.user)
    setAuthOpen(false)

    await createDraft()
   }

  }catch(e){
   setError(e.message)
  }finally{
   setBusy(false)
  }
 }

 return <><Header simple/>
  <main className="journey-bg eg-simple-admission">
   <div className="eg-admission-shell">

    <Link to="/college-intelligence" className="back-link">
     <ArrowLeft size={16}/> College Intelligence
    </Link>

    <header className="eg-admission-heading">
     <div className="eg-icon-tile">
      <GraduationCap size={28} strokeWidth={1.8}/>
     </div>
     <div className="eg-admission-heading-copy">
      <span className="eyebrow">COLLEGE INTELLIGENCE</span>
      <h1>Find your ideal college.</h1>
      <p>Personalized admission guidance for your counselling round.</p>
     </div>
    </header>

    <section className="eg-admission-card">

     {!review?<form onSubmit={reviewDetails}>

      <div className="eg-admission-section">
       <label id="exam-label" className="eg-form-label">
        <GraduationCap size={18}/> Entrance examination
       </label>
       <div className="eg-exam-grid"
        role="group" aria-labelledby="exam-label">

        {['KCET','COMEDK'].map(exam=>
         <button type="button" key={exam}
          aria-pressed={form.exam===exam}
          className={'eg-exam-option '+(
           form.exam===exam?'selected':''
          )}
          onClick={()=>update('exam',exam)}>

          <div>
           <strong>{exam}</strong>
           <small>{exam==='KCET'
            ?'Karnataka CET'
            :'COMEDK UGET'}</small>
          </div>

          {form.exam===exam&&<Check size={20}/>}
         </button>)}

       </div>
      </div>

      <div className="eg-admission-grid">

       <div className="eg-admission-field">

        <label htmlFor="student-rank"
         className="eg-form-label">
         <Hash size={18}/> Your rank
        </label>

        <input
         id="student-rank"
         className="input"
         required
         type="text"
         inputMode={form.exam==='KCET'
          ?'decimal':'numeric'}
         placeholder="e.g. 15000"
         value={form.rank}
         onChange={e=>update('rank',e.target.value)}
         aria-invalid={Boolean(form.rank&&
          !validRank(form.rank,form.exam))}
        />

        {form.rank&&!validRank(form.rank,form.exam)&&
         <small className="eg-field-error">
          Enter a valid {form.exam} rank.
         </small>}

       </div>

       <div className="eg-admission-field">

        <label htmlFor="student-category"
         className="eg-form-label">
         <Users size={18}/> Reservation category
        </label>

        <select
         id="student-category"
         required
         className="input select"
         value={form.category}
         disabled={!categories.length}
         onChange={e=>update('category',e.target.value)}
        >
         <option value="">Select your category</option>

         {categories.map(category=>
          <option key={category} value={category}>
           {category}
           {historicalCategories.includes(category)
            ?' (Historical)':''}
          </option>)}

        </select>

       </div>
      </div>

      <div className="eg-admission-section">
       <label id="round-label" className="eg-form-label">
        <BookOpen size={18}/> Counselling round
       </label>

       <div className="eg-round-grid"
        role="group" aria-labelledby="round-label">

        {[1,2,3].map(round=>
         <button
          type="button"
          key={round}
          aria-pressed={form.round_no===round}
          className={'eg-round-option '+(
           form.round_no===round?'selected':''
          )}
          onClick={()=>update('round_no',round)}
         >
          Round {round}
          {form.round_no===round&&<Check size={16}/>}
         </button>
        )}

       </div>
      </div>

      {categoryNotice&&
       <StatePanel
        title="Historical category guidance"
        description={categoryNotice}
       />}

      <div className="eg-admission-section">

       <label htmlFor="student-branch"
        className="eg-form-label">
        <BookOpen size={18}/> Preferred engineering branch
       </label>

       <select
        id="student-branch"
        required
        className="input select"
        value={form.branch}
        disabled={!form.category||optionsLoading||
         !branches.length}
        onChange={e=>update('branch',e.target.value)}
       >

        <option value="">
         {!form.category?'Select category first':
          optionsLoading?'Loading branches...':
          'Select your engineering branch'}
        </option>

        {branches.map(branch=>
         <option key={branch.value} value={branch.value}>
          {branch.label}
         </option>)}

       </select>

       <p className="eg-field-note">
        Not sure which branch to choose?
        {' '}<Link to="/career-intelligence">
         Explore free Career Intelligence
        </Link>.
       </p>

      </div>

      <div className="eg-admission-section">
       <div className="eg-form-label-row">
        <span id="location-label" className="eg-form-label">
         <MapPin size={18}/> Preferred location
        </span>
        <span className="eg-optional">Optional</span>
       </div>

       <div className="eg-location-grid" role="group" aria-labelledby="location-label">
        <button type="button"
         aria-pressed={!form.locations.length}
         className={'eg-location-chip eg-location-any '+(!form.locations.length?'selected':'')}
         onClick={()=>setForm(old=>({...old,locations:[]}))}>
         {!form.locations.length&&<Check size={15}/>} Anywhere in Karnataka
        </button>
        {(showAllCities?cities:cities.slice(0,12)).map(city=>
         <button type="button" key={city}
          aria-pressed={form.locations.includes(city)}
          className={'eg-location-chip '+(form.locations.includes(city)?'selected':'')}
          onClick={()=>toggleCity(city)}>
          {form.locations.includes(city)&&<Check size={15}/>}{city}
         </button>)}
        {cities.length>12&&<button type="button" className="eg-location-more"
         onClick={()=>setShowAllCities(v=>!v)}>
         {showAllCities?'Show fewer':`+${cities.length-12} more cities`}
        </button>}
       </div>

       <p className="eg-field-note">
        Leave as “Anywhere” to see every college. Pick up to 5 cities to
        only see colleges located there.
       </p>
      </div>

      {optionsLoading&&<StatePanel loading
       title="Loading available admission options"/>}

      {optionsError&&<>
       <StatePanel error title="Admission options unavailable"
        description={optionsError}/>
       <Button variant="outline" onClick={()=>{
        setForm(old=>({...old,category:'',branch:''}))
        setReload(old=>old+1)
       }}>
        Retry
       </Button>
      </>}

      {!optionsLoading&&!optionsError&&
       form.category&&!branches.length&&
       <StatePanel
        title="No matching branches available"
        description="Usable evidence is not available for this exact category and counselling round."
       />}

      <div className="eg-admission-notice">
       <Info size={19}/>
       <p>
        EduGuide automatically selects applicable historical
        admission evidence. Recommendations are not an
        admission guarantee.
       </p>
      </div>

      {error&&<StatePanel error title="Unable to continue"
       description={error}/>}

      <div className="eg-admission-action">
       <div>
        <small>Personalized report</small>
        <strong>{price==null?'See checkout':rupees(price)}</strong>
       </div>

       <Button type="submit" loading={busy}
        disabled={!valid||busy}>
        Review and continue <ArrowRight size={18}/>
       </Button>
      </div>

     </form>:<>

      <button className="text-button"
       disabled={busy}
       onClick={()=>{
        setReview(false)
        setTerms(false)
        setDisclaimer(false)
        setError('')
       }}>
       <ArrowLeft size={15}/> Edit admission details
      </button>

      <h2 className="eg-review-title">
       Confirm your details
      </h2>

      <div className="review-list">
       {[
        ['Examination',form.exam],
        ['Rank',formatRank(form.rank)],
        ['Category',form.category],
        ['Counselling round','Round '+form.round_no],
        ['Preferred location',form.locations.length?form.locations.join(', '):'Anywhere in Karnataka'],
        ['Engineering branch',
          branches.find(item=>item.value===form.branch)?.label
          ||form.branch]
       ].map(([label,value])=>
        <div className="review-row" key={label}>
         <span>{label}</span>
         <strong>{value}</strong>
        </div>)}
      </div>

      {coverageInfo?.reference_year&&
       <div className="eg-admission-notice">
        <Info size={19}/>
        <p>
         {coverageInfo.historical_only
          ?`Historical comparison only: ${form.category}, Round ${form.round_no}, evidence through ${coverageInfo.reference_year}. Current-cycle forecasts are unavailable for this category.`
          :`Round ${form.round_no} guidance uses evidence through ${coverageInfo.reference_year}. Forecasts are estimates, not official allotments.`}
        </p>
       </div>}

      <section className="consent-panel">

       <h3>Before you continue</h3>

       {legal?.legal_review_required&&
        <p className="legal-draft-banner">
         Development preview. Legal policies require
         approval before live payments.
        </p>}

       <label className="consent-option">
        <input type="checkbox" checked={terms}
         onChange={e=>setTerms(e.target.checked)}/>
        <span>
         I agree to the <Link to="/legal/terms"
          target="_blank" rel="noopener noreferrer">
          Terms of Service</Link> and acknowledge the
         {' '}<Link to="/legal/privacy"
          target="_blank" rel="noopener noreferrer">
          Privacy Notice</Link>. <b>(Required)</b>
        </span>
       </label>

       <label className="consent-option">
        <input type="checkbox" checked={disclaimer}
         onChange={e=>setDisclaimer(e.target.checked)}/>
        <span>
         I understand that recommendations do not guarantee
         admission or seat allotment.
         {' '}<Link to="/legal/disclaimer"
          target="_blank" rel="noopener noreferrer">
          Read the disclaimer</Link>. <b>(Required)</b>
        </span>
       </label>

       <label className="consent-option">
        <input type="checkbox" checked={optIn}
         onChange={e=>setOptIn(e.target.checked)}/>
        <span>
         Send me optional counselling and product updates.
        </span>
       </label>

      </section>

      {!legal?.documents&&
       <StatePanel error title="Legal documents unavailable"/>}

      {error&&!authOpen&&
       <StatePanel error title="Unable to continue"
        description={error}/>}

      <div className="eg-admission-action">

       <div>
        <small>One personalized report</small>
        <strong>{price==null?'See checkout':rupees(price)}</strong>
       </div>

       <Button loading={busy}
        disabled={!terms||!disclaimer||
         !legal?.documents||!valid||busy}
        onClick={begin}>
        Continue to checkout <LockKeyhole size={17}/>
       </Button>

      </div>
     </>}

    </section>

    <div className="eg-admission-trust">
     <span><ShieldCheck size={16}/> Secure checkout</span>
     <span><LockKeyhole size={16}/> Private report</span>
     <span><BookOpen size={16}/> Evidence-led guidance</span>
    </div>

    <p className="eg-field-note">
     <Link to="/guide">How to use EduGuide</Link>
     {' | '}
     <Link to="/legal/privacy">Privacy Notice</Link>
    </p>

   </div>
  </main>

  <Modal open={authOpen}
   onClose={()=>{if(!busy)setAuthOpen(false)}}
   title="Verify your email">

   <div className="auth-modal">

    <div className="auth-emblem"><Mail size={25}/></div>

    <h2>{otpStage==='email'
     ?'Save your report'
     :'Enter verification code'}</h2>

    <form onSubmit={verifyEmail}>

     {otpStage==='email'?<>

      <label htmlFor="otp-email">Email address</label>

      <input id="otp-email"
       type="email" required className="input"
       autoFocus
       value={email}
       onChange={e=>setEmail(e.target.value)}
       placeholder="you@example.com"/>

     </>:<>

      <label htmlFor="otp-code">Six-digit code</label>

      <input id="otp-code"
       className="input otp-input"
       required pattern="[0-9]{6}"
       inputMode="numeric" maxLength={6}
       value={code}
       onChange={e=>setCode(
        e.target.value.replace(/\D/g,'')
       )}/>

      {demoCode&&
       <div className="demo-otp">
        Demo code: {demoCode}
        {' '}<button type="button"
         onClick={()=>setCode(demoCode)}>
         Use code
        </button>
       </div>}

     </>}

     <Button type="submit" loading={busy}
      className="w-full"
      disabled={busy||
       (otpStage==='code'&&code.length!==6)}>
      {otpStage==='email'
       ?'Send verification code':'Verify and continue'}
      <ArrowRight size={17}/>
     </Button>

    </form>

    {otpStage==='code'&&
     <button className="text-button"
      onClick={()=>{
       setOtpStage('email')
       setCode('')
       setError('')
      }}>
      Change email
     </button>}

    {error&&<StatePanel error
     title="Verification unavailable"
     description={error}/>}

    <SecureNote/>

   </div>
  </Modal>
 </>
}
