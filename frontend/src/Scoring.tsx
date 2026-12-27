import {useEffect,useState} from 'react'
import {createPortal} from 'react-dom'
import type Map from 'ol/Map'
import {unByKey} from 'ol/Observable'
import VectorLayer from 'ol/layer/Vector'
import VectorSource from 'ol/source/Vector'
import GeoJSON from 'ol/format/GeoJSON'
import {Fill,Stroke,Style} from 'ol/style'
import {fromLonLat} from 'ol/proj'

type Criterion={id:string;label:string;unit:string;limits:string;family:string;maximum:number|null;direction:string}
type Rule={feature:string;unit:string;enabled:boolean;weight:number;minimum:number|null;maximum:number|null}
type Profile={areas:string[];residential_only:boolean;min_coverage:number;rules:Rule[]}
type Catalog={criteria:Record<string,Criterion>;areas:Record<string,string>;demos:{name:string;profile:Profile}[];defaults:Profile}
type Result={h3:string;score:number|null;coverage:number|null;status:string;suitability:string;origin:number[]}
type Detail=Result&{areas:string[];strengths:string[];weaknesses:string[];criteria:(Rule&{
 value:number|null;utility:number|null;contribution:number|null;check:string|null;source:string;date:string;reason:string|null})[]}
const states:Record<string,string>={eligible:'Подходит',rejected:'Нарушено обязательное условие',
 unknown_required:'Обязательное условие не проверено',incomplete:'Мало данных для рейтинга',inactive:'Нет активных критериев'}
const checks:Record<string,string>={pass:'Выполнено',fail:'Нарушено',unknown:'Не проверено'}
const gaps:Record<string,string>={outside_snap_limit:'нет узла поблизости',blocked_connectors:'подход преграждён',
 isolated_component:'нет цели в компоненте графа',no_directed_path:'нет пути',no_valid_pixels:'нет пикселей',
 no_mapped_target:'нет в выборке',no_access_point:'вход неизвестен'}
const kinds:Record<string,string>={residential:'Жилая застройка',industrial:'Промзона',unknown:'Тип неизвестен',water:'Вода',possible:'Возможна застройка'}
const palette=['#b44334','#e88b44','#e9c953','#80bb89','#08776e','#70345d','#737e94','#c8c9d2']
const styles=palette.map(c=>new Style({fill:new Fill({color:c+'ba'}),stroke:new Stroke({width:1,color:'#fff'})}))
const val=(v:number|null)=>v==null?'—':Number(v.toFixed(2))
const fmt=new GeoJSON()

async function post(path:string,profile:Profile,signal:AbortSignal){
 const r=await fetch('/api/scoring/'+path,{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(profile),signal})
 if(!r.ok)throw Error(r.status===413?'Приблизьте карту':r.status===422?'Проверьте выбранные территории и границы условий':'Ошибка расчёта · '+r.status)
 return r.json()
}

export function Scoring({map}:{map:Map}){
 const [catalog,setCatalog]=useState<Catalog>()
 const [profile,setProfile]=useState<Profile>()
 const [choice,choose]=useState('')
 const [top,setTop]=useState<{total:number;ranked:number;top:Result[]}>()
 const [card,show]=useState<Detail>()
 const [focus,select]=useState('')
 const [message,tell]=useState('Загрузка критериев…')
 const [error,warn]=useState('')
 useEffect(()=>{
   const c=new AbortController()
   fetch('/api/scoring/criteria',{signal:c.signal}).then(r=>r.json()).then((data:Catalog)=>{
     if(!c.signal.aborted){setCatalog(data);setProfile(data.defaults);tell('')}
   }).catch(()=>{if(!c.signal.aborted)tell('Критерии недоступны')})
   return ()=>c.abort()
 },[])
 useEffect(()=>{
   if(!profile)return
   const c=new AbortController()
   setTop(undefined);warn('');show(undefined);select('')
   const timer=setTimeout(()=>post('top?limit=5',profile,c.signal).then(data=>{
     if(!c.signal.aborted)setTop(data)
   }).catch(e=>{if(!c.signal.aborted)warn(e.message)}),300)
   return ()=>{clearTimeout(timer);c.abort()}
 },[profile])
 useEffect(()=>{
   if(!profile)return
   const source=new VectorSource()
   const layer=new VectorLayer({source,zIndex:15})
   map.addLayer(layer)
   let timer:ReturnType<typeof setTimeout>,request:AbortController|undefined
   const draw=()=>{
     clearTimeout(timer);request?.abort()
     source.clear()
     if((map.getView().getZoom()??0)<11){tell('Приблизьте до z11');return}
     tell('Расчёт…')
     timer=setTimeout(async()=>{
       const bbox=map.getView().calculateExtent(map.getSize()).join(',')
       request=new AbortController()
       const signal=request.signal
       try{
         const data=await post('grid?bbox='+bbox,profile,signal)
         if(signal.aborted)return
         const features=fmt.readFeatures(data,{featureProjection:'EPSG:3857'})
         for(const f of features){
           const status=f.get('status'),score=f.get('score')
           const i=status==='rejected'?5:status==='inactive'?7:status!=='eligible'?6:
             score===null?7:Math.min(4,Math.floor(score/20))
           f.setStyle(styles[i])
         }
         source.addFeatures(features)
         tell(features.length+' ячеек в окне')
       }catch(e){if(!signal.aborted)tell((e as Error).message)}
     },300)
   }
   const move=map.on('moveend',draw)
   const click=map.on('singleclick',e=>select(source.getFeaturesAtCoordinate(e.coordinate)[0]?.get('h3')||''))
   draw()
   return ()=>{clearTimeout(timer);request?.abort();unByKey([click,move]);map.removeLayer(layer)}
 },[map,profile])
 useEffect(()=>{
   show(undefined)
   if(!focus||!profile)return
   const c=new AbortController()
   post('cell/'+focus,profile,c.signal).then(data=>{if(!c.signal.aborted)show(data)})
    .catch(e=>{if(!c.signal.aborted)warn(e.message)})
   return ()=>c.abort()
 },[focus,profile])
 if(!catalog||!profile)return <div>{message}</div>
 const {criteria,areas,demos,defaults}=catalog
 const update=(patch:Partial<Profile>)=>{choose('');setProfile({...profile,...patch})}
 const defs=Object.values(criteria)
 const families=[...new Set(defs.map(d=>d.family))]
 return <div className="scoring">
   <div className="score-tools"><select aria-label="Демонстрационный профиль" value={choice} onChange={e=>{
     choose(e.target.value);setProfile(e.target.value?demos[Number(e.target.value)].profile:defaults)
   }}><option value="">Свой профиль</option>{demos.map((d,i)=><option value={i} key={i}>{d.name}</option>)}</select>
   <button onClick={()=>{choose('');setProfile({...defaults})}}>Сброс</button></div>
   <label><input type="checkbox" checked={profile.residential_only} onChange={e=>update({residential_only:e.target.checked})}/>Только с жилыми зданиями</label>
   <details><summary>Область поиска и полнота</summary>
     {Object.entries(areas).map(([id,name])=><label key={id}><input type="checkbox" checked={profile.areas.includes(id)}
       onChange={e=>update({areas:e.target.checked?[...profile.areas,id]:profile.areas.filter(a=>a!==id)})}/>{name}</label>)}
     <label>Минимум данных, % <input type="number" min={0} max={100} value={profile.min_coverage}
       onChange={e=>update({min_coverage:Number(e.target.value)})}/></label>
   </details>
   <div className="ramp">{['0–19','20–39','40–59','60–79','80–100'].map((l,i)=><span key={l} style={{borderTop:'8px solid '+palette[i]}}>{l}</span>)}</div>
   <div className="keyline">{['Отказ','Мало данных','Без балла'].map((l,i)=><span key={l}><i style={{background:palette[5+i]}}/>{l}</span>)}</div>
   <div role="status">{message}</div>{error&&<div role="alert">{error}</div>}
   {top&&<details open className="leaders"><summary>Лучшие · в рейтинге {top.ranked} из {top.total}</summary>
     {top.top.map(t=><button key={t.h3} onClick={()=>{
       select(t.h3);map.getView().animate({center:fromLonLat(t.origin),zoom:16,duration:280})
     }}>{t.h3} · {val(t.score)}</button>)}
   </details>}
   <strong>Критерии · важность 0–5</strong>
   <small>Границы обязательны, если заполнены. Вес 0 оставляет только проверку границ.</small>
   {families.map(family=>{
      const options=defs.filter(d=>d.family===family)
      const found=profile.rules.find(r=>criteria[r.feature].family===family)
      const rule=found||{feature:options[0].id,unit:options[0].unit,weight:1,enabled:false,minimum:null,maximum:null}
      const def=criteria[rule.feature]
      const edit=(patch:Partial<Rule>)=>update({rules:[...profile.rules.filter(r=>r!==found),{...rule,...patch}]})
      return <div className="criterion" key={family}>
       <label><input type="checkbox" checked={rule.enabled} onChange={e=>edit({enabled:e.target.checked})}/>{def.label}</label>
       {rule.enabled&&<>
         {options.length>1&&<select aria-label={'Показатель '+def.label} value={rule.feature}
           onChange={e=>edit({feature:e.target.value,unit:criteria[e.target.value].unit,minimum:null,maximum:null})}>
           {options.map(o=><option key={o.id} value={o.id}>{o.label} · {o.unit}</option>)}</select>}
         {options.length>1&&(rule.minimum!==null||rule.maximum!==null)&&<small>Смена показателя сбросит его границы.</small>}
         <small>{def.direction==='minimize'?'Меньше лучше':'Больше лучше'} · {def.unit}</small>
         <label>Вес <input type="range" min="0" max="5" aria-label={'Вес '+def.label} value={rule.weight}
            onChange={e=>edit({weight:Number(e.target.value)})}/><b>{rule.weight}</b></label>
         <div className="bounds">{(['minimum','maximum'] as const).map(k=><label key={k}>{k==='minimum'?'Мин.':'Макс.'}
           <input type="number" min="0" max={def.maximum??undefined} step={def.unit==='шт.'?1:'any'}
             value={rule[k]??''} onChange={e=>edit({[k]:e.target.value===''?null:Number(e.target.value)})}/></label>)}</div>
         <small>{def.limits}</small>
       </>}
      </div>
   })}
   {card&&createPortal(<div className="info cell score-card">
     <button onClick={()=>select('')}>×</button><strong>{card.h3}</strong>
     <div>{card.areas.join(', ')} · {kinds[card.suitability]}</div>
     <h3>{states[card.status]}</h3>
     <div>{card.status==='eligible'?'Рейтинг':'Оценка вне топа'} {val(card.score)} / 100 · полнота {val(card.coverage)}%</div>
     {card.strengths.length>0&&<div>Плюсы · {card.strengths.map(k=>criteria[k].label).join(', ')}</div>}
     {card.weaknesses.length>0&&<div>Минусы · {card.weaknesses.map(k=>criteria[k].label).join(', ')}</div>}
     {card.criteria.map(c=><section key={c.feature}><b>{criteria[c.feature].label}</b> · {c.value===null?gaps[c.reason||'']||'нет данных':val(c.value)+' '+c.unit}
       {c.check&&<div>{checks[c.check]} · {c.minimum!==null?'≥ '+c.minimum:''} {c.maximum!==null?'≤ '+c.maximum:''} {c.unit}</div>}
       {c.weight>0&&<div>Вес {c.weight} · полезность {val(c.utility)} · вклад {val(c.contribution)}</div>}
       <small>{c.source} · {c.date}</small></section>)}
   </div>,map.getTargetElement()!.parentElement!)}
 </div>
}
