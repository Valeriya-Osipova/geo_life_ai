import {useEffect,useRef,useState} from 'react'
import {Send,Square,Trash2} from 'lucide-react'
import {areaName,locationName,territories,type Catalog,type Detail,type Profile,type Rule,type Saved,type Settings,type Summary,type XY} from './model'
import {Editor} from './Preferences'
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
type Reply={answer:{intent:keyof typeof phrases;features:string[];question:string|null;guidance:string|null};profile:Profile|null
 relaxed:string[];focus:string|null;summary:Summary|null;detail:Detail|null
 usage:{input:number;output:number;cached:number;usd:number;session_usd:number}}
type Line={user:boolean;text:string}
type Job={message:string;confirmed:boolean;profile:Profile}
export function useChat(profile:Profile,selected:string){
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
   if(base.current!==profile){stop();display(undefined);fail(undefined);warn('');base.current=profile}
 },[profile])
 function stop(){controller.current?.abort();wait(false)}
 function clear(){stop();recent.current=null;id.current='';set([]);write('');display(undefined);warn('');fail(undefined);lock(false)}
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
       body:JSON.stringify({...job,session:id.current,recent_results:recent.current===job.profile,selected:job.confirmed?null:selected||null,history})})
     if(res.status===402){lock(true);throw Error('Лимит расходов AI. Ручной режим доступен.')}
     if(res.status===429)throw Error('Слишком много запросов. Повторите позже.')
     if(res.status===404)throw Error('Выберите место внутри области поиска.')
     if(res.status===504)throw Error('Ассистент не успел ответить. Попробуйте ещё раз.')
     if(res.status===503)throw Error('Ассистент временно недоступен.')
     if(!res.ok)throw Error('Ответ не получен или не прошёл проверку.')
     const data:Reply=await res.json()
     if(c.signal.aborted)return
     display({base:job.profile,data})
     if(data.summary)recent.current=job.profile
     const answer=data.answer.question||data.answer.guidance||phrases[data.answer.intent]
     set(prev=>[...prev,{user:false,text:answer}])
   }catch(e){
     if(!c.signal.aborted){fail(job);warn(e instanceof TypeError?'Нет связи с сервисом.':(e as Error).message)}
   }finally{if(!c.signal.aborted)wait(false)}
 }
 return {enabled,lines,text,write,busy,error,failed,locked,reply:result?.base===profile?result.data:undefined,
   clear,send,stop,cancel:()=>{display(undefined);set(prev=>[...prev,{user:true,text:'Предложение отменено'}])}}
}

type Props={catalog:Catalog;settings:Settings;update:(p:Partial<Settings>)=>void;chat:ReturnType<typeof useChat>
 go:(s:Saved)=>void;move:(v:{center:XY;zoom:number})=>void}
function describe(r:Rule){
 return (r.enabled?'Вес '+r.weight:'Выключено')+' · '+({default:'по умолчанию',minimize:'меньше',maximize:'больше',
   range:'диапазон',target:'цель',threshold:'порог',piecewise:'своя шкала'} as Record<string,string>)[r.curve]+
   (r.params.length?' '+r.params.slice(0,-1).join('–')+' ± '+r.params.at(-1)+' '+r.unit:'')+
   (r.minimum!=null?' · обязательно ≥ '+r.minimum+' '+r.unit:'')+(r.maximum!=null?' · обязательно ≤ '+r.maximum+' '+r.unit:'')
}
function Proposal({initial,props}:{initial:Profile;props:Props}){
 const {settings:{profile},catalog,update,chat,move}=props
 const [next,set]=useState(initial)
 const [agreed,agree]=useState(false)
 const [error,warn]=useState('')
 const before=profile.rules.filter(r=>r.enabled)
 const after=next.rules.filter(r=>r.enabled)
 const relaxed=before.filter(r=>{
    const v=after.find(a=>a.feature===r.feature)
    return (r.minimum!=null&&(v?.minimum==null||v.minimum<r.minimum))||(r.maximum!=null&&(v?.maximum==null||v.maximum>r.maximum))
 })
 const removed=before.filter(r=>!after.some(a=>a.feature===r.feature))
 const area=areaName(profile)!==areaName(next)
 function apply(){
   if(next.rules.some(r=>r.enabled&&((r.minimum!=null&&r.maximum!=null&&r.minimum>r.maximum)||
     r.params.some(v=>!Number.isFinite(v))||(r.params.length&&r.params.at(-1)!<=0)||
     (r.curve==='range'&&r.params[0]>r.params[1])))){warn('Проверьте границы и допуски.');return}
   update({profile:next,template:'custom'})
   const t=territories.find(t=>t.name===areaName(next))
   if(area&&t)move({center:t.center,zoom:t.zoom})
   chat.send({message:'Подтверждаю изменения. Объясни результаты.',profile:next,confirmed:true})
 }
 return <form className="proposal" onSubmit={e=>{e.preventDefault();if(!relaxed.length||agreed)apply()}}>
   <strong>Предложенные веса и условия</strong>
   {area&&<p>Область поиска · {areaName(profile)} → <b>{areaName(next)}</b></p>}
   {removed.map(r=><p key={r.feature}>Убрать · {catalog.criteria[r.feature].label} ({describe(r)})</p>)}
   {next.rules.map((r,i)=>{
     const old=before.find(a=>a.feature===r.feature)
     if(!initial.rules[i].enabled||old&&describe(old)===describe(initial.rules[i]))return null
     return <div key={r.feature}>
       {old&&<small>Было · {describe(old)}</small>}
       <Editor options={[catalog.criteria[r.feature]]} rule={r} change={v=>{
         agree(false);set({...next,rules:next.rules.map(a=>a===r?v:a)})
       }}/>
       <p>{describe(r)}</p>
     </div>
   })}
   {!!relaxed.length&&<label className="check"><input type="checkbox" checked={agreed} onChange={e=>agree(e.target.checked)}/>
    Согласен ослабить обязательные условия · {relaxed.map(r=>catalog.criteria[r.feature].label).join(', ')}</label>}
   {error&&<p role="alert">{error}</p>}
   <button type="submit" className="primary" disabled={!!relaxed.length&&!agreed}>Применить и объяснить</button>
   <button type="button" className="link" onClick={chat.cancel}>Отменить предложение</button>
 </form>
}

export function Chat(props:Props){
 const {chat:c,go,move,catalog}=props
 const d=c.reply
 const target=territories.find(t=>String(t.id)===d?.focus)
 const card=d?.detail
 const last=useRef<HTMLDivElement>(null)
 useEffect(()=>{last.current?.scrollIntoView({block:'start'})},[c.lines,c.error,c.busy])
 return <section className="assistant chat">
   <button className="link" onClick={c.clear}><Trash2/>Новый диалог</button>
   <small>OpenAI получит текст и контекст. Не пишите личные данные.</small>
   {!c.lines.length&&['Метро желательно до 10 минут пешком','Покажи лучшие места в Мурино','Почему такая оценка?'].map(q=>
     <button className="starter" key={q} onClick={()=>c.write(q)}>{q}</button>)}
   <div aria-live="polite">{c.lines.map((l,i)=><div key={i} ref={i===c.lines.length-1?last:null}
     className={l.user?'bubble mine':'bubble'}>{l.text}</div>)}</div>
   {d?.profile&&<Proposal initial={d.profile} props={props}/>}
   {target&&<button className="link" onClick={()=>move({center:target.center,zoom:target.zoom})}>Показать · {target.name}</button>}
   {d?.summary&&<>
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
   {d&&<details><summary>Расходы · ≈ ${d.usage.session_usd.toFixed(5)} за диалог</summary>
     <small>Запрос ≈ ${d.usage.usd.toFixed(5)} · вход {d.usage.input} · кеш {d.usage.cached} · выход {d.usage.output}</small></details>}
   {c.error&&<p role="alert">{c.error}</p>}
   {c.failed&&!c.locked&&<button className="link" onClick={()=>c.send(c.failed,true)}>Повторить запрос</button>}
   {!d?.profile&&<form onSubmit={e=>{e.preventDefault();c.send()}}>
     <textarea maxLength={1200} aria-label="Сообщение ассистенту" placeholder="Что важно рядом с домом?" value={c.text}
       disabled={c.busy||c.locked} onChange={e=>c.write(e.target.value)}/>
     {c.busy?<button type="button" className="primary" onClick={c.stop}><Square/>Обработка · Остановить</button>:
       <button type="submit" className="primary" disabled={!c.text.trim()||c.locked}><Send/>Отправить</button>}
   </form>}
 </section>
}
