import {useState} from 'react'
import {TrainFront,ShoppingBag,Bike,Trees,GraduationCap,HeartPulse,Building2,ChevronDown,LayoutGrid,Sparkles,Send} from 'lucide-react'
import {makeRule,defaults,type Catalog,type Settings,type Metric,type Rule} from './model'
import {ru} from './ru'
import {useRequest} from './client'
const icons=[TrainFront,ShoppingBag,Bike,Trees,GraduationCap,HeartPulse,Building2]
type Props={catalog:Catalog;settings:Settings;update:(p:Partial<Settings>)=>void}

function Editor({options,rule,change}:{options:Metric[];rule?:Rule;change:(r:Rule)=>void}){
 const m=options.find(o=>o.id===rule?.feature)||options[0]
 const r=rule||{...makeRule(m),enabled:false}
 const edit=(patch:Partial<Rule>)=>change({...r,...patch})
 const label=ru.labels[m.id]||m.label
 const hard=r.minimum!=null||r.maximum!=null
 const [a,b]=[m.points[0][0],m.points[m.points.length-1][0]]
 const mid=Math.round((a+b)/2)
 const tolerance=Math.max(1,Math.round((b-a)/2))
 const input=(title:string,value:number|null,set:(n:number|null)=>void)=>
  <label>{title}<input type="number" min={0} step={m.unit==='шт.'?1:'any'} max={m.maximum??undefined}
    value={value??''} onChange={e=>set(e.target.value===''?null:Number(e.target.value))}/></label>
 return <div className="criterion">
   <label className="switch"><span>{label}</span><input type="checkbox" checked={r.enabled} onChange={e=>edit({enabled:e.target.checked})}/></label>
   {r.enabled&&<>
     <label className="slider">Важность <b>{r.weight} из 5</b>
      <input type="range" min="0" max="5" aria-label={'Важность · '+label} style={{'--value':r.weight*20+'%'} as React.CSSProperties}
       value={r.weight} onChange={e=>edit({weight:Number(e.target.value)})}/></label>
     <details>
       <summary>Условия · {m.unit}{hard?' · обязательно':''}</summary>
       <p>{m.limits}</p>
       {options.length>1&&<label>Показатель<select value={m.id} onChange={e=>{
         if(hard&&!window.confirm('Смена показателя сбросит заданные границы. Продолжить?'))return
         change({...makeRule(options.find(o=>o.id===e.target.value)!),weight:r.weight})
       }}>{options.map(o=><option key={o.id} value={o.id}>{o.label} · {o.unit}</option>)}</select></label>}
       <label>Цель<select value={r.curve} onChange={e=>{
         const curve=e.target.value
         edit({curve,params:curve==='target'?[mid,tolerance]:curve==='range'?[a,b,tolerance]:[]})
       }}>
         <option value="default">По умолчанию · {m.direction==='minimize'?'меньше':'больше'} лучше</option>
         <option value="minimize">Чем меньше, тем лучше</option><option value="maximize">Чем больше, тем лучше</option>
         <option value="target">Желаемое значение</option><option value="range">Желаемый диапазон</option>
       </select></label>
       <div className="fields">{r.params.map((v,i)=> <span key={i}>{input(i===r.params.length-1?'Допуск':r.curve==='target'?'Цель':i?'До':'От',v,
         n=>edit({params:r.params.map((x,j)=>i===j?n??0:x)}))}</span>)}</div>
       <label className="check"><input type="checkbox" checked={hard} onChange={e=>edit(e.target.checked?
         (m.direction==='minimize'?{maximum:m.points[1]?.[1]===.5?m.points[1][0]:mid}:{minimum:mid}):{minimum:null,maximum:null})}/> Обязательное условие</label>
       {hard&&<div className="fields">{input('Минимум',r.minimum,n=>edit({minimum:n}))}{input('Максимум',r.maximum,n=>edit({maximum:n}))}</div>}
       {!r.weight&&<p>Вес 0 отключает вклад в балл. Заданные границы продолжают действовать.</p>}
     </details>
   </>}
 </div>
}
export function Preferences({catalog,settings,update}:Props){
 const {profile,template}=settings
 const [open,setOpen]=useState(0)
 const defs=Object.values(catalog.criteria)
 return <>
  <div className="select-profile"><LayoutGrid/><select aria-label="Шаблон предпочтений" value={template} onChange={e=>{
    const v=e.target.value
    if(v==='custom')return
    const rules=v==='empty'?[]:v==='base'?defaults(catalog).profile.rules:catalog.demos[Number(v)].profile.rules
    update({template:v,profile:{...profile,rules}})
  }}>
   {template==='custom'&&<option value="custom">Мои настройки</option>}
   <option value="base">Базовый набор</option><option value="empty">С чистого листа</option>
   <optgroup label="Примеры профилей">{catalog.demos.map((d,i)=><option key={i} value={i}>{d.name}</option>)}</optgroup>
  </select><ChevronDown/></div>
  <div className="section-title">Критерии <button onClick={()=>update({template:'empty',profile:{...profile,rules:[]}})}>Очистить</button></div>
  {ru.sections.map(([title,...groups],i)=>{
    const Icon=icons[i]
    const count=profile.rules.filter(r=>r.enabled&&groups.includes(catalog.criteria[r.feature].family)).length
    return <section className="group" key={title}>
      <button className="group-head" aria-expanded={open===i} onClick={()=>setOpen(i===open?-1:i)}>
        <span className="category"><Icon/></span>{title}{!!count&&<small>{count}</small>}<ChevronDown/>
      </button>
      {open===i&&groups.map(family=>{
        const found=profile.rules.find(r=>catalog.criteria[r.feature].family===family)
        return <Editor key={family} options={defs.filter(m=>m.family===family)} rule={found}
          change={r=>update({template:'custom',profile:{...profile,rules:[...profile.rules.filter(item=>item!==found),r]}})}/>
      })}
    </section>
  })}
 </>
}

function Message({text}:{text:string}){return <p className="message">{text}</p>}
export function Assistant({settings,catalog}:Props){
 const response=useRequest<{preview:null|{
   preferences:{feature:string;direction:string;weight:number}[]
   constraints:{feature:string;unit:string;value:number;op:string}[]
   unsupported:string[]
 }}>('scoring/validate',settings.profile,0,0)
 const preview=response.data?.preview
 return <section className="assistant">
   <h3><Sparkles/> AI-ассистент</h3>
   <Message text="Ассистент пока не подключён. Вы можете настроить критерии вручную. Текст никуда не отправляется."/>
   <p>Здесь можно будет описать идеальное место, уточнить пожелания, изменить настройки и задать вопросы о результатах.</p>
   <h3>Ваши предпочтения</h3>
   {response.error&&<p>{response.error}</p>}
   {preview===null&&<p>Пока нет выбранных критериев.</p>}
   {preview?.preferences.map(r=><p key={r.feature}>{catalog.criteria[r.feature].label} · {r.direction==='maximize'?'больше':'меньше'} · вес {r.weight}</p>)}
   {preview?.constraints.map(r=><p key={r.feature+r.op}>{catalog.criteria[r.feature].label} {r.op==='gte'?'≥':'≤'} {r.value} {r.unit}</p>)}
   {preview?.unsupported.map(k=><p key={k}>{catalog.criteria[k].label} · цель доступна только в ручном режиме</p>)}
   <textarea disabled aria-label="Сообщение ассистенту" placeholder="Опишите идеальное место…"/>
   <button disabled><Send/> Отправить</button>
 </section>
}
