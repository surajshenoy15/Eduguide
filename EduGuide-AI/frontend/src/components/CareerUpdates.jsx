
import React,{useEffect,useState} from 'react'
import {api} from '../lib/api'

export default function CareerUpdates(){

 const [prefs,setPrefs]=useState(null)
 const [feed,setFeed]=useState({items:[],unread:0})
 const [error,setError]=useState('')
 const [busy,setBusy]=useState(false)

 async function refresh(){

   const result=await api('/career/updates')

   setFeed(result)
 }

 useEffect(()=>{

   let active=true

   api('/career/updates/preferences')
     .then(async value=>{
       if(!active)return
       setPrefs(value)
       const result=await api('/career/updates')
       if(active)setFeed(result)
     })
     .catch(e=>{
       if(active&&e.status!==409)setError(e.message)
     })

   return ()=>{active=false}

 },[])

 useEffect(()=>{

   if(!prefs?.enabled)return

   const timer=setInterval(()=>{
     refresh().catch(e=>setError(e.message))
   },60000)

   return ()=>clearInterval(timer)

 },[prefs?.enabled])

 async function save(){

   setBusy(true)
   setError('')

   try{

     const result=await api('/career/updates/preferences',{
       method:'POST',
       body:{
         enabled:prefs.enabled,
         domains:prefs.domains
       }
     })

     setPrefs(old=>({...old,...result}))

     await refresh()

   }catch(e){

     setError(e.message)

   }finally{

     setBusy(false)
   }
 }

 async function markRead(id){

   try{

     await api('/career/updates/'+encodeURIComponent(id)+'/read',{
       method:'POST',body:{}
     })

     await refresh()

   }catch(e){

     setError(e.message)
   }
 }

 if(!prefs){

   return error
     ?<p role="alert">{error}</p>
     :null
 }

 return <section className="admin-panel"
   style={{padding:20,margin:'20px 0'}}>

   <h2>Career updates {feed.unread>0&&
     <span>({feed.unread} unread)</span>}
   </h2>

   <p className="muted">
     Experimental source-linked technology news,
     research and dated hiring information.
   </p>

   <label style={{display:'flex',gap:10,alignItems:'center'}}>
     <input type="checkbox"
       checked={prefs.enabled}
       disabled={busy}
       onChange={e=>setPrefs(old=>({
         ...old,enabled:e.target.checked
       }))}/>
     Receive personalized in-app career updates
   </label>

   <div style={{
     display:'flex',flexWrap:'wrap',gap:8,
     margin:'16px 0'
   }}>

     {prefs.available_domains.map(domain=>
       <button key={domain}
         type="button"
         disabled={busy||!prefs.enabled}
         className={'btn btn-sm '+(
           prefs.domains.includes(domain)
             ?'btn-primary':'btn-outline'
         )}
         aria-pressed={prefs.domains.includes(domain)}
         onClick={()=>setPrefs(old=>({
           ...old,
           domains:old.domains.includes(domain)
             ?old.domains.filter(x=>x!==domain)
             :[...old.domains,domain]
         }))}>
         {domain}
       </button>
     )}

   </div>

   <button type="button" className="btn btn-primary"
     disabled={busy||(prefs.enabled&&!prefs.domains.length)}
     onClick={save}>
     {busy?'Saving...':'Save preferences'}
   </button>

   {error&&<p role="alert">{error}</p>}

   <p className="muted" style={{marginTop:16}}>
     New updates appear after the next successful
     research cycle. No email notifications are sent.
   </p>

   {prefs.enabled&&<>
     {!feed.items.length&&<p>
       No matching updates are available yet.
     </p>}

     {feed.items.map(item=>
       <article key={item.id}
         style={{padding:'14px 0',borderTop:'1px solid #ddd'}}>

         <p className="muted">
           {item.domains.join(' / ')}
         </p>

         <h3>{item.title}</h3>

         <p>
           {item.provider} · {item.source_date}
         </p>

         <a href={item.source_url}
           target="_blank"
           rel="noopener noreferrer">
           Read original source
         </a>

         {!item.is_read&&<button
           type="button"
           className="btn btn-outline btn-sm"
           style={{marginLeft:12}}
           onClick={()=>markRead(item.id)}>
           Mark as read
         </button>}

       </article>
     )}
   </>}

   <small>
     Source metadata is not a guarantee of job availability
     or future career growth.
   </small>

 </section>
}
