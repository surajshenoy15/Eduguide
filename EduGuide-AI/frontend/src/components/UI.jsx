import React, {createContext,useContext,useEffect,useState} from 'react'
import {Link,NavLink,useNavigate} from 'react-router-dom'
import {GraduationCap,ArrowRight,ChevronDown,Menu,X,Check,LogOut,ShieldCheck,Sparkles,LoaderCircle,Info,LockKeyhole} from 'lucide-react'
import {Toaster,toast} from 'sonner'
import {api,initials} from '../lib/api'
import {BrandLoader} from './Motion'

const AuthContext=createContext(null)
export function AuthProvider({children}) {
  const [user,setUser]=useState(null),[loading,setLoading]=useState(true)
  useEffect(()=>{api('/auth/me').then(x=>setUser(x.user)).catch(()=>{}).finally(()=>setLoading(false))},[])
  const logout=async()=>{await api('/auth/logout',{method:'POST',body:{}});setUser(null);toast.success('Signed out')}
  return <AuthContext.Provider value={{user,setUser,loading,logout}}>{children}</AuthContext.Provider>
}
export const useAuth=()=>useContext(AuthContext)
export function Brand({compact=false}){return <Link className="brand" to="/" aria-label="EduGuide AI home"><span className="brand-icon"><GraduationCap size={22} strokeWidth={2.3}/></span>{!compact&&<span>EduGuide<span className="brand-ai"> AI</span></span>}</Link>}
export function Button({children,variant='primary',size='',loading=false,icon:Icon, ...props}){return <button {...props} disabled={props.disabled||loading} className={`btn btn-${variant} ${size&&'btn-'+size} ${props.className||''}`}>{loading?<BrandLoader small/>:Icon&&<Icon size={17}/>}<span>{children}</span></button>}
export function Field({label,hint,required=false,error,children}){return <div className="field"><div className="field-header"><label className="field-label">{label}{required&&<em> *</em>}</label>{hint&&<span className="field-hint">{hint}</span>}</div>{children}{error&&<small className="field-error">{error}</small>}</div>}
export function Loader({label='Loading'}){return <div className="center-loader"><BrandLoader label={label}/><span>{label.replace(/[.…]+$/,'')}<span className="dots"/></span></div>}
export function Skeleton(){return <div className="skeleton-list">{[0,1,2,3].map(i=><div className="skeleton-item" key={i}><div className="skeleton-circle shimmer"/><div className="skeleton-lines"><div className="shimmer"/><div className="shimmer short"/></div></div>)}</div>}
export function SectionLabel({children}){return <span className="eyebrow">{children}</span>}
export function AppToast(){return <Toaster position="bottom-right" richColors closeButton duration={3500} toastOptions={{className:'eduguide-toast'}}/>}
export const notify={success:(s)=>toast.success(s),error:(s)=>toast.error(s),info:(s)=>toast.info(s),loading:(s)=>toast.loading(s),dismiss:(id)=>toast.dismiss(id)}
export function Header({simple=false}){
  const {user,logout}=useAuth(),[open,setOpen]=useState(false)
  return <header className="site-header"><div className="shell nav"><Brand/>
    {!simple&&<nav className={`nav-links ${open?'open':''}`} aria-label="Primary navigation"><NavLink to="/college-intelligence" onClick={()=>setOpen(false)}>College Intelligence</NavLink>
<NavLink to="/career-intelligence" onClick={()=>setOpen(false)}>Career Intelligence</NavLink><NavLink to="/guide" onClick={()=>setOpen(false)}>How to use</NavLink><NavLink to="/my-predictions" onClick={()=>setOpen(false)}>My predictions</NavLink></nav>}
    <div className="nav-actions">{user?<><span className="user-pill" title={user.email}>{initials(user.email)}</span><button className="icon-btn nav-logout" onClick={logout} title="Sign out" aria-label="Sign out"><LogOut size={17}/></button></>:<span className="nav-hint"><LockKeyhole size={14}/> No login needed to explore</span>}
      {!simple&&<Link className="btn btn-primary btn-sm" to="/predict">Get started <ArrowRight size={15}/></Link>}
      {!simple&&<button className="icon-btn mobile-menu" aria-label="Toggle menu" aria-expanded={open} onClick={()=>setOpen(v=>!v)}>{open?<X size={21}/>:<Menu size={21}/>}</button>}
    </div></div></header>
}
export function Footer(){return <footer className="footer eg-footer"><div className="shell">
  <div className="eg-footer-grid">
    <div className="eg-footer-brand"><Brand/><p>Evidence-led KCET and COMEDK admission guidance and free career exploration for engineering aspirants.</p></div>
    <div><h4>Product</h4><Link to="/college-intelligence">College Intelligence</Link><Link to="/career-intelligence">Career Intelligence</Link><Link to="/predict">Start a prediction</Link><Link to="/my-predictions">My predictions</Link></div>
    <div><h4>Resources</h4><Link to="/guide">How to use</Link><Link to="/legal/disclaimer">Admission disclaimer</Link></div>
    <div><h4>Legal</h4><Link to="/legal/terms">Terms</Link><Link to="/legal/privacy">Privacy</Link></div>
  </div>
  <div className="eg-footer-bottom"><span>© {new Date().getFullYear()} EduGuide AI</span><span>Guidance, not a guaranteed admission outcome. Always verify official counselling rules.</span></div>
</div></footer>}
export function Stepper({step}){let steps=['Your rank','Preferences','Review'];return <div className="stepper">{steps.map((s,i)=><React.Fragment key={s}><div className={'step '+(i===step?'active':i<step?'done':'')}><span>{i<step?<Check size={14}/>:i+1}</span><b>{s}</b></div>{i<2&&<div className={'step-line '+(i<step?'done':'')}/>}</React.Fragment>)}</div>}
export function Modal({open,onClose,children,title}){
  useEffect(()=>{if(!open)return;const fn=e=>{if(e.key==='Escape')onClose?.()};window.addEventListener('keydown',fn);return()=>window.removeEventListener('keydown',fn)},[open,onClose])
  if(!open)return null
  return <div className="modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)onClose?.()}}><div className="modal" role="dialog" aria-modal="true" aria-label={title||'Dialog'}><button className="modal-close icon-btn" aria-label="Close" onClick={onClose}><X size={20}/></button>{children}</div></div>
}
export function SecureNote(){return <div className="secure-note"><ShieldCheck size={15}/> Your details are kept private. Payments are processed securely by Cashfree.</div>}
