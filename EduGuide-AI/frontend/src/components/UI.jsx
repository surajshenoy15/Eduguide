import React, {createContext,useContext,useEffect,useRef,useState} from 'react'
import {Link,NavLink,useLocation} from 'react-router-dom'
import {GraduationCap,Menu,X,LogOut,ShieldCheck} from 'lucide-react'
import {Toaster,toast} from 'sonner'
import {api,initials} from '../lib/api'
import {BrandLoader} from './Motion'

const AuthContext=createContext(null)
export function AuthProvider({children}) {
  const [user,setUser]=useState(null),[loading,setLoading]=useState(true)
  useEffect(()=>{api('/auth/me').then(x=>setUser(x.user)).catch(()=>{}).finally(()=>setLoading(false))},[])
  useEffect(()=>{const onExpired=e=>{if(!e.detail.staff)setUser(null)};window.addEventListener('eduguide:signed-out',onExpired);return()=>window.removeEventListener('eduguide:signed-out',onExpired)},[])
  const logout=async()=>{await api('/auth/logout',{method:'POST',body:{}});setUser(null);toast.success('Signed out')}
  return <AuthContext.Provider value={{user,setUser,loading,logout}}>{children}</AuthContext.Provider>
}
export const useAuth=()=>useContext(AuthContext)
export function Brand({compact=false}){return <Link className="brand" to="/" aria-label="Namma College home"><span className="brand-icon"><GraduationCap size={22} strokeWidth={2.3}/></span>{!compact&&<span>Namma<span className="brand-ai"> College</span></span>}</Link>}
export function Button({children,variant='primary',size='',loading=false,icon:Icon, ...props}){return <button {...props} disabled={props.disabled||loading} className={`btn btn-${variant} ${size&&'btn-'+size} ${props.className||''}`}>{loading?<BrandLoader small/>:Icon&&<Icon size={17}/>}<span>{children}</span></button>}
export function Field({label,hint,required=false,error,children}){return <div className="field"><div className="field-header"><label className="field-label">{label}{required&&<em> *</em>}</label>{hint&&<span className="field-hint">{hint}</span>}</div>{children}{error&&<small className="field-error">{error}</small>}</div>}
export function Loader({label='Loading'}){return <div className="center-loader"><BrandLoader label={label}/><span>{label.replace(/[.…]+$/,'')}<span className="dots"/></span></div>}
export function Skeleton(){return <div className="skeleton-list">{[0,1,2,3].map(i=><div className="skeleton-item" key={i}><div className="skeleton-circle shimmer"/><div className="skeleton-lines"><div className="shimmer"/><div className="shimmer short"/></div></div>)}</div>}
export function SectionLabel({children}){return <span className="eyebrow">{children}</span>}
export function AppToast(){return <Toaster position="top-right" offset={{top:68,right:20}} mobileOffset={{top:60,left:12,right:12}} closeButton duration={3500} toastOptions={{className:'eduguide-toast'}}/>}
export const notify={success:(s)=>toast.success(s),error:(s)=>toast.error(s),info:(s)=>toast.info(s),loading:(s)=>toast.loading(s),dismiss:(id)=>toast.dismiss(id)}
const NAV=[['/college-intelligence','Colleges'],['/career-intelligence','Careers','Free'],['/guide','How it works'],['/my-predictions','My reports']]
export function Header({simple=false}){
  const {user,logout}=useAuth(),[open,setOpen]=useState(false)
  const loc=useLocation(),btn=useRef(null),sheet=useRef(null)
  useEffect(()=>{setOpen(false)},[loc.pathname])
  useEffect(()=>{
    if(!open)return
    const onKey=e=>{if(e.key==='Escape'){setOpen(false);btn.current?.focus()}}
    document.addEventListener('keydown',onKey);document.body.classList.add('gn-locked')
    sheet.current?.querySelector('a')?.focus()
    return()=>{document.removeEventListener('keydown',onKey);document.body.classList.remove('gn-locked')}
  },[open])
  const links=NAV.map(([to,label,tag])=><NavLink key={to} to={to} className="gn-link">{label}{tag&&<span className="gn-tag">{tag}</span>}</NavLink>)
  return <header className="gn">
    <div className="gn-bar">
      <Brand/>
      {!simple&&<nav className="gn-links" aria-label="Main">{links}</nav>}
      <div className="gn-end">
        {user&&<div className={'gn-account'+(simple?' always':'')}><span className="gn-user" aria-hidden="true">{initials(user.email)}</span><span className="gn-email" title={user.email}>{user.email}</span>
          <button type="button" className="gn-out" onClick={logout}><LogOut size={15} aria-hidden="true"/>Sign out</button></div>}
        {!simple&&<Link className="gn-cta" to="/predict">Find my colleges</Link>}
        {!simple&&<button ref={btn} type="button" className="gn-menu" aria-label={open?'Close menu':'Open menu'} aria-expanded={open} aria-controls="gn-sheet" onClick={()=>setOpen(v=>!v)}>{open?<X size={20}/>:<Menu size={20}/>}</button>}
      </div>
    </div>
    {!simple&&open&&<>
      <div className="gn-scrim" onClick={()=>setOpen(false)} aria-hidden="true"/>
      <nav id="gn-sheet" ref={sheet} className="gn-sheet" aria-label="Main">
        {links}
        <Link className="gn-sheet-cta" to="/predict">Find my colleges</Link>
        {user&&<div className="gn-sheet-account"><span>Signed in as <b>{user.email}</b></span><button type="button" className="gn-out" onClick={()=>{setOpen(false);logout()}}><LogOut size={16} aria-hidden="true"/>Sign out</button></div>}
      </nav>
    </>}
  </header>
}
export function Footer(){return <footer className="nc-foot" role="contentinfo"><div className="nc-foot-in">
  <div className="nc-foot-top">
    <div className="nc-foot-brand"><Brand/><p>College lists from published KCET and COMEDK closing ranks, plus free career guidance for engineering students in Karnataka.</p></div>
    <nav className="nc-foot-cols" aria-label="Footer">
      <div><h4>Product</h4><Link to="/predict">Find my colleges</Link><Link to="/career-intelligence">Careers</Link><Link to="/my-predictions">My reports</Link></div>
      <div><h4>Help</h4><Link to="/guide">How it works</Link><Link to="/legal/disclaimer">Admission disclaimer</Link></div>
      <div><h4>Legal</h4><Link to="/legal/terms">Terms of Service</Link><Link to="/legal/privacy">Privacy Policy</Link></div>
    </nav>
  </div>
  <div className="nc-foot-bottom"><span>© {new Date().getFullYear()} Namma College</span><span>Predictions are estimates, not guaranteed admission. Not affiliated with KEA or COMEDK.</span></div>
</div></footer>}
export function Modal({open,onClose,children,title}){
  useEffect(()=>{if(!open)return;const fn=e=>{if(e.key==='Escape')onClose?.()};window.addEventListener('keydown',fn);return()=>window.removeEventListener('keydown',fn)},[open,onClose])
  if(!open)return null
  return <div className="modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)onClose?.()}}><div className="modal" role="dialog" aria-modal="true" aria-label={title||'Dialog'}><button className="modal-close icon-btn" aria-label="Close" onClick={onClose}><X size={20}/></button>{children}</div></div>
}
export function SecureNote(){return <div className="secure-note"><ShieldCheck size={15}/> Your details are kept private. Payments are processed securely by Cashfree.</div>}
