import {useEffect,useState} from 'react'
import {createPortal} from 'react-dom'
import type Map from 'ol/Map'
import {unByKey} from 'ol/Observable'
import VectorLayer from 'ol/layer/Vector'
import VectorSource from 'ol/source/Vector'
import GeoJSON from 'ol/format/GeoJSON'
import Feature from 'ol/Feature'
import Point from 'ol/geom/Point'
import {Fill,Stroke,Style,Circle} from 'ol/style'
import {toLonLat} from 'ol/proj'
import {Scoring} from './Scoring'

type Metric={label:string;unit:string;value:number|null;status:string;reason:string|null;source:string;version:string;flags:string[]}
type Cell={h3:string;areas:string[];area_m2:number;suitability:string;snap_m:number|null;features:Record<string,Metric>
 quality:number;summary:Record<string,{date:string;computed:number;missing:number;usage:string;grid_total:number;grid_values:number}>}
const reasons:Record<string,string>={snap_failed:'нет безопасной привязки',no_path_in_graph:'нет пути в графе',
 outside_snap_limit:'в радиусе привязки нет узлов пешеходной сети',
 blocked_connectors:'все подходы к узлам в радиусе привязки пересекают преграды',
 isolated_component:'на этом участке пешеходной сети нет привязанного объекта категории',
 no_directed_path:'в графе нет пути с учётом направлений движения',
 no_access_point:'нет точки доступа',no_valid_pixels:'нет пикселей',no_mapped_target:'нет в выборке',
 no_source_geometry:'нет геометрии',not_computed:'не рассчитано'}
const types:Record<string,string>={possible:'Возможна жилая застройка',residential:'Жилая застройка',water:'Вода',industrial:'Промзона',unknown:'Тип неизвестен'}
const colors=['#12766d','#62bf9f','#edcf72','#ee9259','#c04553','#979caa']
const format=new GeoJSON()
const projection={featureProjection:'EPSG:3857'}
function thresholds(key:string,unit:string){
 if(key==='quality')return [35,60,85,100]
 if(unit==='мин')return [5,10,15,30]
 if(unit==='м')return [300,600,1000,2000]
 if(unit==='%')return [5,20,40,70]
 return key==='density'?[10,50,100,200]:[1,5,10,20]
}

export function Analytics({map,mode,setMode}:{map:Map;mode:string;setMode:(s:string)=>void}){
 const [registry,setRegistry]=useState<Record<string,Metric>>({})
 const [metric,select]=useState('entrance_min')
 const [message,setMessage]=useState('')
 const [cell,show]=useState<Cell>()
 const [speed,setSpeed]=useState(4.5)
 const [onlyHomes,setOnlyHomes]=useState(false)
 const [limit,setLimit]=useState<number>()
 const selected=cell?.features[metric]
 const [reset,clear]=useState(0)
 const unit=metric==='quality'?'%':registry[metric]?.unit||'мин'
 const levels=thresholds(metric,unit)
 const palette=unit==='мин'||unit==='м'?colors:[...colors.slice(0,5).reverse(),colors[5]]
 useEffect(()=>{
   fetch('/api/metrics').then(r=>r.json()).then(data=>{setRegistry(data.features);setSpeed(data.speed_kmh);setLimit(data.max_snap_m)}).catch(()=>setMessage('Нет реестра'))
 },[])
 useEffect(()=>{
   show(undefined);setMessage('')
   if(mode==='base'||mode==='score')return
   let request:AbortController|undefined
   const source=new VectorSource()
   const layer=new VectorLayer({source,zIndex:10})
   map.addLayer(layer)
   const start=()=>{
     request?.abort()
     request=new AbortController()
     return request.signal
   }
   const marks=palette.map(c=>new Style({fill:new Fill({color:c+'88'}),stroke:new Stroke({width:1.4,color:'#fff'})}))
   const draw=async()=>{
     if(mode!=='grid')return
     const signal=start()
     source.clear()
     if((map.getView().getZoom()??0)<11){setMessage('Приблизьте до z11');return}
     setMessage('Загрузка…')
     try{
       const bbox=map.getView().calculateExtent(map.getSize()).join(',')
       const res=await fetch('/api/grid?feature='+metric+'&residential_only='+onlyHomes+'&bbox='+bbox,{signal})
       if(!res.ok){if(!signal.aborted)setMessage(res.status===413?'Приблизьте карту':'Ошибка H3');return}
       const data=await res.json()
       if(signal.aborted)return
       const features=format.readFeatures(data,projection)
       let missing=0
       for(const f of features){
         const v=f.get('value')
         if(v===null)missing++
         f.setStyle(marks[v===null?5:levels.filter(x=>v>=x).length])
       }
       source.addFeatures(features)
       setMessage(features.length+' ячеек · без данных '+missing)
     }catch{if(!signal.aborted)setMessage('Ошибка H3')}
   }
   const move=map.on('moveend',draw)
   void draw()
   let points:number[][]=[]
   if(mode==='route')setMessage('Выберите начало на карте')
   const click=map.on('singleclick',async e=>{
     if(mode==='grid'){
       const f=source.getFeaturesAtCoordinate(e.coordinate)[0]
       if(!f)return
       const signal=start()
       try{
         const r=await fetch('/api/cell/'+f.get('h3'),{signal})
         if(!r.ok)throw Error()
         const data=await r.json()
         if(!signal.aborted)show(data)
       }catch{if(!signal.aborted)setMessage('Ошибка карточки')}
       return
     }
     const signal=start()
     if(points.length===2){points=[];source.clear()}
     points.push(toLonLat(e.coordinate))
     const marker=new Feature(new Point(e.coordinate))
     marker.setStyle(new Style({zIndex:12,image:new Circle({radius:8,stroke:new Stroke({color:'white',width:3}),
       fill:new Fill({color:points.length===1?'#008575':'#ad3248'})})}))
     source.addFeature(marker)
     if(points.length===1){setMessage('Выберите конец маршрута');return}
     const [[x,y],[a,b]]=points
     setMessage('Расчёт маршрута…')
     try{
       const res=await fetch('/api/route?lon1='+x+'&lat1='+y+'&lon2='+a+'&lat2='+b+'&speed='+speed,{signal})
       const route=await res.json()
       if(signal.aborted)return
       if(!res.ok){setMessage('Проверьте точки и скорость');return}
       if(route.status!=='VALID'){setMessage(route.status==='MISSING'?'Нет привязки к графу':'Нет пути в графе');return}
       const coords=route.geometry.coordinates
       for(const line of [coords.slice(1,-1),coords.slice(0,2),coords.slice(-2)]){
         if(line.length<2)continue
         const feature=format.readFeature({type:'Feature',geometry:{type:'LineString',coordinates:line}},projection) as Feature
         feature.setStyle(new Style({stroke:new Stroke({width:5,color:'#482cb9',lineDash:line.length===2?[5,6]:undefined})}))
         source.addFeature(feature)
       }
       setMessage(route.distance_m+' м · ≈ '+route.minutes+' мин. Подходы '+route.snap_m.join(' / ')+' м')
     }catch{if(!signal.aborted)setMessage('Маршрут недоступен')}
   })
   return ()=>{request?.abort();unByKey([click,move]);map.removeLayer(layer)}
 },[map,mode,metric,speed,reset,unit,onlyHomes])
 return <div className="analytics">
   <nav>{[['base','Объекты'],['grid','H3'],['route','Маршрут'],['score','Рейтинг']].map(([key,title])=>
     <button key={key} aria-pressed={mode===key} onClick={()=>setMode(key)}>{title}</button>)}</nav>
   {mode==='score'&&<Scoring map={map}/>}
   {mode==='grid'&&<>
     <label><input type="checkbox" checked={onlyHomes} onChange={e=>setOnlyHomes(e.target.checked)}/> Только с жилыми зданиями</label>
     <select aria-label="Признак" value={metric} onChange={e=>select(e.target.value)}>
       <option value="quality">Качество · полнота расчёта, %</option>
       {Object.entries(registry).map(([k,v])=><option key={k} value={k}>{v.label} · {v.unit}</option>)}
     </select>
     {metric==='quality'&&<small>Доля признаков со значением. Точность данных оценивается отдельно.</small>}
     <div className="ramp">{palette.slice(0,5).map((c,i)=><span key={i} style={{borderTop:'8px solid '+c}}>{i?'≥'+levels[i-1]:'<'+levels[0]}</span>)}</div>
     <div><i style={{background:palette[5],display:'inline-block'}}/> Нет данных · шкала в {unit}</div>
   </>}
   {mode==='route'&&<div>Скорость <input aria-label="км/ч" type="number" step="0.5" min="0.5" max="12" value={speed}
      onChange={e=>setSpeed(Number(e.target.value))}/> км/ч <button onClick={()=>clear(reset+1)}>Сброс</button></div>}
   {message&&<div role="status">{message}</div>}
   {cell&&createPortal(<div className="info cell"><button onClick={()=>show(undefined)}>×</button>
     <strong>{cell.h3}</strong><div>{cell.areas.join(', ')} · {Math.round(cell.area_m2)} м²</div>
     <div>{types[cell.suitability]} · привязка {cell.snap_m===null?'—':Math.round(cell.snap_m)+' м'}</div>
     {selected?.value===null&&<section className="gap-reason">
       <b>{selected.label}</b> · {selected.status==='ERROR'?'ошибка расчёта':reasons[selected.reason||'']||'нет результата'}.
       {cell.snap_m===null&&limit&&selected.flags.includes('modelled_walk')&&<> Радиус {limit} м.</>}
       {cell.suitability==='water'&&<> Вода занимает не менее 98% по WorldCover.</>}
     </section>}
     <p>Полнота расчёта · {cell.quality}%<br/>Раскройте признак для проверки источника.</p>
     {Object.entries(cell.features).map(([k,f])=><details key={k} className={metric===k?'chosen':''}>
       <summary>{f.label} <b>{f.value===null?reasons[f.reason||'']||f.status:f.value+' '+f.unit}</b></summary>
       <small>{f.source} · {cell.summary[k]?.date||f.version} · {f.status}<br/>
         {cell.summary[k]&&<>По жилым ячейкам рассчитано {cell.summary[k].computed}%, без значения {cell.summary[k].missing}%.<br/>
           По всей сетке есть значения в {cell.summary[k].grid_values} из {cell.summary[k].grid_total} ячеек. {cell.summary[k].usage}<br/></>}
         {f.flags.join(' · ')}</small></details>)}
     <small>OSM 24.12.2026 · WorldCover 2021. Расчётное время, без ожидания на переходах.</small>
   </div>,map.getTargetElement()!.parentElement!)}
 </div>
}
