import {useEffect,useRef,useState} from 'react'
import {Send,Square,Plus} from 'lucide-react'
import {areaName,locationName,territories,type Catalog,type Detail,type Profile,type Saved,type Settings,type Summary,type XY} from './model'

import {ru} from './ru'
import {request} from './client'

const phrases={
 proposal:'Проверьте предложенные изменения перед применением.',
 explain:'Вот результаты по текущим настройкам.',
 coverage:'Полнота учитывает веса известных признаков. Непроверенные обязательные условия исключают место из подборки.',
 tradeoffs:'Обратите внимание на слабые стороны и невыполненные условия.',
 impact:'Чем больше вес, тем сильнее показатель влияет на рейтинг. Обязательные границы исключают места независимо от веса.',
 unsupported:'Для этого запроса нет подтверждённых данных. Попробуйте выбрать другой критерий.',
 help:'Могу подобрать места, объяснить оценку или предложить изменения настроек.',
 clarify:'Уточните пожелания.'
}
type Reply={applied?:boolean;profile_intent?:'replace_profile'|'update_profile';answer:{intent:keyof typeof phrases;features:string[];question:string|null;guidance:string|null};profile:Profile|null
 relaxed:string[];focus:string|null;summary:Summary|null;detail:Detail|null
 usage:{input:number;output:number;cached:number;usd:number;session_usd:number}}
type Line={user:boolean;text:string}
type Job={message:string;confirmed:boolean;profile:Profile}
export function useChat(settings:Settings,selected:string,update:(s:Partial<Settings>)=>void,move:(v:{center:XY;zoom:number})=>void){
 const {profile}=settings
 const [previous,remember]=useState<Pick<Settings,'profile'|'template'|'center'|'zoom'|'metric'>>()
 function undo(){
   if(!previous)return
   stop();display(undefined);recent.current=null
   update(previous);move({center:previous.center,zoom:previous.zoom});remember(undefined)
   set([{user:false,text:'Вернул прежние настройки.'}])
 }
 const [enabled,enable]=useState(false)
 const [lines,set]=useState<Line[]>([])
 const [text,write]=useState('')
 const [busy,wait]=useState(false)
 const [error,warn]=useState('')
 const [failed,fail]=useState<Job>()
 const [locked,lock]=useState(false)
 const [result,display]=useState<{base:Profile;data:Reply}>()
 const id=useRef('')
 const controller=useRef<AbortController|null>(null)
 const base=useRef(profile)
 const recent=useRef<Profile|null>(null)
 useEffect(()=>{
   const c=new AbortController()
   const refresh=()=>request<{enabled:boolean}>('ai/status',c.signal).then(r=>enable(r.enabled)).catch(()=>{})
   refresh()
   window.addEventListener('focus',refresh)
   return ()=>{window.removeEventListener('focus',refresh);c.abort();controller.current?.abort()}
 },[])
 useEffect(()=>{
   if(base.current!==profile){remember(undefined);stop();display(undefined);fail(undefined);warn('');base.current=profile}
 },[profile])
 function stop(){controller.current?.abort();wait(false)}
 function clear(){stop();remember(undefined);recent.current=null;id.current='';set([]);write('');display(undefined);warn('');fail(undefined);lock(false)}
 function startSearch(defaults:Profile){
   clear()
   const {template,center,zoom,metric}=settings
   remember({profile,template,center,zoom,metric})
   const next={...defaults,rules:[]}
   base.current=next
   update({profile:next,template:'empty'})
 }
 async function send(job:Job={message:text.trim(),profile,confirmed:false},retry=false){
   if(busy||locked||!job.message)return
   const c=new AbortController()
   controller.current=c
   base.current=job.profile
   id.current ||= crypto.randomUUID()
   display(undefined);warn('');fail(undefined);wait(true);write('')
   const history=(retry?lines.slice(0,-1):lines).slice(-6).map(l=>(l.user?'Пользователь: ':'Ассистент: ')+l.text.slice(0,320))
   if(!retry)set(prev=>[...prev.slice(-18),{user:true,text:job.message}])
   try{
     const res=await fetch('/api/ai/chat',{method:'POST',signal:c.signal,headers:{'Content-Type':'application/json','X-LifeMap':'chat'},
       body:JSON.stringify({...job,automatic:true,session:id.current,recent_results:recent.current===job.profile,selected:job.confirmed?null:selected||null,history})})
     if(res.status===402){lock(true);throw Error('Ассистент на паузе. Настройки доступны вручную.')}
     if(res.status===429)throw Error('Слишком много запросов. Повторите позже.')
     if(res.status===404)throw Error('Выберите место внутри области поиска.')
     if(res.status===504)throw Error('Ассистент не успел ответить. Попробуйте ещё раз.')
     if(res.status===503)throw Error('Ассистент временно недоступен.')
     if(!res.ok)throw Error('Ответ не получен или не прошёл проверку.')
     const data:Reply=await res.json()
     if(c.signal.aborted)return
     if(base.current!==job.profile)return
     if(data.applied&&data.profile&&!data.relaxed.length){
       const next=data.profile
       const {template,center,zoom,metric}=settings
       remember({profile,template,center,zoom,metric})
       base.current=next
       update({profile:next,template:'custom'})
       if(data.profile_intent==='replace_profile')set([{user:true,text:job.message}])
       const t=territories.find(t=>t.name===areaName(next))
       if(t&&areaName(profile)!==areaName(next)){
         const best=data.summary?.top[0]
         move({center:next.district&&best?best.origin:t.center,zoom:t.zoom})
       }
     }
     display({base:base.current,data})
     if(data.summary)recent.current=base.current
     const answer=data.answer.question||data.answer.guidance||phrases[data.answer.intent]
     set(prev=>[...prev,{user:false,text:answer}])
   }catch(e){
     if(!c.signal.aborted){fail(job);warn(e instanceof TypeError?'Нет связи с сервисом.':(e as Error).message)}
   }finally{if(!c.signal.aborted)wait(false)}
 }
 return {enabled,lines,text,write,busy,error,failed,locked,reply:result?.base===profile?result.data:undefined,
   clear,startSearch,send,stop,undo,previous}
}

type Props={catalog:Catalog;settings:Settings;update:(p:Partial<Settings>)=>void;chat:ReturnType<typeof useChat>
 go:(s:Saved)=>void;move:(v:{center:XY;zoom:number})=>void}
export function Chat(props:Props){
 const {chat:c,go,move,catalog}=props
 const d=c.reply
 const target=territories.find(t=>String(t.id)===d?.focus)
 const card=d?.detail
 const last=useRef<HTMLDivElement>(null)
 useEffect(()=>{last.current?.scrollIntoView({block:'start'})},[c.lines,c.error,c.busy])
 return <section className="assistant chat">
   <button className="link" onClick={()=>c.startSearch(catalog.defaults)}><Plus/>Новый поиск</button>
   <small>Не указывайте личные данные. Текст может передаваться OpenAI.</small>
   {!c.lines.length&&['Хочу жить в Мурино рядом с парком','Добавь торговые центры','До метро не больше 15 минут'].map(q=>
     <button className="starter" key={q} onClick={()=>c.write(q)}>{q}</button>)}
   <div aria-live="polite">{c.lines.map((l,i)=><div key={i} ref={i===c.lines.length-1?last:null}
     className={l.user?'bubble mine':'bubble'}>{l.text}</div>)}</div>
   {c.previous&&<button className="link" disabled={c.busy} onClick={c.undo}>Отменить изменение</button>}
   {target&&<button className="link" onClick={()=>move({center:target.center,zoom:target.zoom})}>Показать · {target.name}</button>}
   {d?.summary&&!d.applied&&<>
     <p>В рейтинге {d.summary.ranked} из {d.summary.total}. Время пешком расчётное.</p>
     {Object.entries(d.summary.statuses).filter(([k])=>k!=='eligible').map(([k,n])=><div key={k}>{ru.status[k]} · {n}</div>)}
     {card&&<div className="proposal">
       <strong>{locationName(card)} · {ru.number(card.score)} / 100</strong>
       <p>{ru.status[card.status]} · полнота {ru.number(card.coverage)}%</p>
       {[...card.criteria].sort((a,b)=>(b.contribution||0)-(a.contribution||0)).map(r=>
         <p key={r.feature}><b>{catalog.criteria[r.feature].label}</b> · {r.value==null?ru.reasons[r.reason||'']||'нет данных':ru.number(r.value)+' '+r.unit}
         {r.contribution!=null&&' · вклад '+ru.number(r.contribution)}
         {r.check&&' · '+({pass:'выполнено',fail:'нарушено',unknown:'не проверено'} as Record<string,string>)[r.check]}
         {card.weaknesses.includes(r.feature)&&' · слабая сторона'}
         {d.answer.features.includes(r.feature)&&r.utility!=null&&<small> · {r.utility>=.5?'ближе к цели':'далеко от цели'}</small>}</p>)}
       <button className="link" onClick={()=>go(card)}>Открыть место</button>
     </div>}
     {d.summary.top.map(r=><button key={r.h3} className="starter" onClick={()=>go(r)}>
       {locationName(r)} · {ru.number(r.score)} / 100 · На карте</button>)}
   </>}

   {c.error&&<p role="alert">{c.error}</p>}
   {c.failed&&!c.locked&&<button className="link" onClick={()=>c.send(c.failed,true)}>Повторить запрос</button>}
   <form className="composer" onSubmit={e=>{e.preventDefault();c.send()}}>
     <textarea rows={1} maxLength={1200} aria-label="Сообщение ассистенту" placeholder="Что важно рядом с домом?" value={c.text}
       onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();c.send()}}}
       disabled={c.busy||c.locked} onChange={e=>c.write(e.target.value)}/>
     {c.busy?<button aria-label="Обработка · Остановить" type="button" onClick={c.stop}><Square size={16}/></button>:
       <button aria-label="Отправить" type="submit" disabled={!c.text.trim()||c.locked}><Send size={18}/></button>}
   </form>
 </section>
}
