
import React from 'react'
import {Link} from 'react-router-dom'
import {ArrowRight,AlertCircle,Info,LoaderCircle,ExternalLink}
 from 'lucide-react'

export function ProductCard({
 icon:Icon,label,title,description,features,to,action,primary=false
}){
 return <article className="eg-product-card">
  <div className="eg-product-top">
   <div className="eg-icon-tile"><Icon size={27} strokeWidth={1.8}/></div>
   <span className="eg-product-label">{label}</span>
  </div>
  <h2>{title}</h2>
  <p className="eg-description">{description}</p>
  <div className="eg-feature-list">
   {features.map(({icon:FeatureIcon,text})=>
    <div className="eg-feature" key={text}>
     <FeatureIcon size={19} strokeWidth={1.8}/>
     <span>{text}</span>
    </div>)}
  </div>
  <Link className={'btn btn-lg '+(primary?'btn-primary':'btn-outline')}
    to={to}>
   {action}<ArrowRight size={18}/>
  </Link>
 </article>
}

export function PageHeading({eyebrow,title,description,children}){
 return <section className="eg-page-heading">
  <div className="eg-heading-copy">
   <span className="eyebrow">{eyebrow}</span>
   <h1>{title}</h1>
   <p>{description}</p>
  </div>
  {children&&<div className="eg-heading-action">{children}</div>}
 </section>
}

export function Panel({icon:Icon,title,description,children}){
 return <section className="eg-panel">
  <div className="eg-panel-heading">
   {Icon&&<div className="eg-icon-tile small">
    <Icon size={22} strokeWidth={1.8}/>
   </div>}
   <div>
    <h2>{title}</h2>
    {description&&<p>{description}</p>}
   </div>
  </div>
  {children}
 </section>
}

export function StatePanel({title,description,loading=false,error=false}){
 const Icon=loading?LoaderCircle:error?AlertCircle:Info
 return <div className="eg-state" role={error?'alert':'status'}>
  <Icon size={24} className={loading?'spin':''}/>
  <div><strong>{title}</strong>
   {description&&<p>{description}</p>}
  </div>
 </div>
}

export function EvidenceCard({item}){
 const url=typeof item.source_url==='string'&&
 /^https?:\/\//i.test(item.source_url)?item.source_url:null

 return <article className="eg-evidence-card">
  <div className="eg-evidence-meta">
   <span className="eg-tag">{item.kind||'Evidence'}</span>
   <span>{item.source_date||'Date unavailable'}</span>
  </div>
  <h3>{item.title}</h3>
  <p>{item.provider}</p>
  <div className="eg-tags">
   {(item.domains||[]).map(domain=>
    <span className="eg-tag" key={domain}>{domain}</span>)}
  </div>
  {url&&<a className="eg-source-link" href={url}
    target="_blank" rel="noopener noreferrer">
    Original source <ExternalLink size={14}/>
  </a>}
 </article>
}
