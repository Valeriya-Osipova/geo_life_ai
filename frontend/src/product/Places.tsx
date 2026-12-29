import {Heart,Footprints,X,ArrowRight,Check,Minus,Plus} from 'lucide-react'
import type {Catalog,Result,Saved,Detail} from './model'
import {locationName} from './model'
import {ru} from './ru'
type Props={catalog:Catalog;toggle:(s:Saved)=>void;saved:Saved[]}
function Save({item,toggle,saved}:{item:Saved}&Pick<Props,'toggle'|'saved'>){
 const yes=saved.some(p=>p.h3===item.h3)
 return <button className="save" aria-pressed={yes} aria-label={yes?'Удалить из избранного':'Добавить в избранное'} onClick={()=>toggle(item)}><Heart fill={yes?'currentColor':'none'}/></button>
}
function Highlights({item,catalog}:{item:Result;catalog:Catalog}){
 const labels=(keys:string[])=>keys.map(k=>ru.labels[k]||catalog.criteria[k].label).join(', ')
 return <div className="pros">
   <div><Plus/>{labels(item.strengths)||'Нет выраженных преимуществ'}</div>
   <div><Minus/>{labels(item.weaknesses)||'Нет выраженных недостатков'}</div>
   {!!item.missing.length&&<p>Нет данных · {labels(item.missing)}</p>}
 </div>
}
function Walk({item,catalog,short=false}:{item:Result;catalog:Catalog;short?:boolean}){
 return <div className="walk"><h4><Footprints/> Пешком</h4>
 {Object.entries(item.walk).filter(([k])=>!short||['entrance','park','grocery','mall'].includes(k)).map(([k,v])=>
 <div key={k}><span>{ru.labels[k+'_min']||catalog.criteria[k+'_min'].label}</span>
 <b>{v===null?'Нет данных':v<1?'< 1 мин':Math.round(v)+' мин'}</b></div>)}</div>
}
export function List({items,go,...p}:Props&{items:(Result|Saved)[];go:(s:Saved)=>void}){
 return <>{items.map(item=><section className="place" key={item.h3}>
  <div className="place-head"><h3>{locationName(item)}</h3><Save {...p} item={item}/></div>
  {item.nearby&&<small>Рядом с улицей · {item.areas.join(', ')}</small>}
  {'score' in item&&<>
    <div className="points"><b>{ru.number(item.score)} / 100</b>Полнота {ru.number(item.coverage)}%</div>
    <Highlights item={item} catalog={p.catalog}/><Walk item={item} catalog={p.catalog} short/>
  </>}
  <button className="link" onClick={()=>go(item)}>На карте <ArrowRight/></button>
 </section>)}</>
}
export function Card({item,catalog,close,metric,ask,...props}:Props&{item:Detail;close:()=>void;metric:string;ask?:()=>void}){
 const required=item.criteria.filter(c=>c.check)
 return <article className="detail pop" aria-label="Карточка территории" key={item.h3}>
  <div className="place-head"><h2>{locationName(item)}</h2><Save item={item} {...props}/><button aria-label="Закрыть карточку" onClick={close}><X/></button></div>
  <small>{item.nearby?'Ориентир рядом · ':''}{item.areas.join(', ')}</small>
  <div className="points"><b>{ru.number(item.score)} / 100</b>Полнота {item.coverage==null?'—':ru.number(item.coverage)+'%'}</div>
  <h4>{ru.status[item.status]}</h4>
  {ask&&<button className="link" onClick={ask}>Обсудить с ассистентом</button>}
  <p>{!required.length?'Нет обязательных условий':item.required==='passed'?'Все обязательные условия выполнены':'Проверьте условия ниже'}</p>
  {metric&&<p>{catalog.criteria[metric].label} · {item.values[metric]==null?ru.reasons[item.reasons[metric]]||'Нет данных':
    ru.number(item.values[metric])+' '+catalog.criteria[metric].unit}</p>}
  {item.score!==null&&<Highlights item={item} catalog={catalog}/>}
  <h3>Ваши критерии</h3>
  {item.criteria.map(c=><div key={c.feature} className="measure">
    <strong>{catalog.criteria[c.feature].label}</strong>
    <span>{c.value==null?ru.reasons[c.reason||'']||'Нет данных':ru.number(c.value)+' '+c.unit}</span>
    {c.check&&<small>{c.check==='pass'?<Check/>:<X/>}{c.check==='fail'?'Условие нарушено':c.check==='unknown'?'Не проверено':'Выполнено'} {c.minimum!=null?'≥ '+c.minimum:''} {c.maximum!=null?'≤ '+c.maximum:''} {c.unit}</small>}
  </div>)}
  <details><summary>Время пешком</summary><Walk item={item} catalog={catalog}/></details>
  <p>Оценка отражает ваши предпочтения. Время в пути расчётное, без ожидания на переходах.</p>
  <small>OpenStreetMap · 24.12.2026<br/>ESA WorldCover · 2021</small>
  <details><summary>Технические данные</summary>
   <p>H3 · {item.h3}<br/>{item.status} · {item.run}</p>
   {item.criteria.map(c=><p key={c.feature}>{c.feature} · вес {c.weight}, полезность {ru.number(c.utility)}, вклад {ru.number(c.contribution)}. {c.flags.join(', ')}</p>)}
  </details>
 </article>
}
