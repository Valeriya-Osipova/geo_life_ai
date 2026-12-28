import {useEffect,useRef,useState} from 'react'
import Map from 'ol/Map'
import View from 'ol/View'
import {defaults} from 'ol/control'
import {unByKey} from 'ol/Observable'
import {fromLonLat,toLonLat} from 'ol/proj'
import {getCenter} from 'ol/extent'
import VectorLayer from 'ol/layer/Vector'
import VectorSource from 'ol/source/Vector'
import GeoJSON from 'ol/format/GeoJSON'
import Feature from 'ol/Feature'
import Point from 'ol/geom/Point'
import Polygon from 'ol/geom/Polygon'
import Draw from 'ol/interaction/Draw'
import {Fill,Stroke,Style,Text,Circle,Icon} from 'ol/style'
import {Plus,Minus,LocateFixed,Layers,ChevronDown,Check,Undo2,X} from 'lucide-react'
import type {Settings,Metric,XY} from './model'
import {home,initialZoom} from './model'
import {request} from './client'
import {ru} from './ru'

const format=new GeoJSON({featureProjection:'EPSG:3857'})
const fill=(color:string)=>new Fill({color})
const stroke=(color:string,width:number)=>new Stroke({color,width})
const land=(color:string)=>new Style({fill:fill(color)})
const road=(color:string,width:number,zIndex:number)=>new Style({stroke:stroke(color,width),zIndex})
const colors=['#d97763','#efa555','#efd470','#90c87e','#30956e','#965269','#9099a7','#a2c6ba']
const cuts=[40,60,75,90]
function cartography(z:number){
 const k=Math.max(.4,Math.min(3,2**((z-13)*.5)))
 return {water:[land('#a5d6ed')],park:[land('#b9dbb4')],residential:[land('#d7d4cb')],
 street:[road('#fff',1.8*k,1)],avenue:[road('#dedbd3',4*k,2),road('#fff',3.3*k,3)],
 main:[road('#ecd397',5*k,4),road('#fff4c9',3.6*k,5)]} as Record<string,Style[]>
}
function label(name:string,line=false){
 const text=new Text({text:name,font:line?'500 11px sans-serif':'bold 12px sans-serif',
   fill:fill(line?'#6a6d6c':'#3e5564'),stroke:stroke('#ffffffef',3),
   placement:line?'line':'point',offsetY:line?0:15,overflow:false})
 return new Style({text,image:line?undefined:new Circle({radius:5,fill:fill('#487696'),stroke:stroke('white',2)})})
}
function makeLayer(zIndex:number,declutter=false){
 return new VectorLayer({source:new VectorSource<Feature>(),zIndex,declutter,updateWhileAnimating:false})
}
function scorePin(n:number){
 const svg='<svg xmlns="http://www.w3.org/2000/svg" width="48" height="34"><rect x="3" y="4" width="42" height="29" rx="14" fill="#192e2433"/><rect x="3" y="2" width="42" height="28" rx="14" fill="white" stroke="#28624d" stroke-width="1.5"/><text x="24" y="21" font-family="Arial" font-weight="bold" font-size="14" text-anchor="middle" fill="#194936">'+n+'</text></svg>'
 return new Style({image:new Icon({src:'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg)})})
}
const outline=new Style({fill:fill('#ffffff05'),stroke:stroke('#113d30',3.5)})
const drawStyle=new Style({fill:fill('#28624d15'),stroke:new Stroke({width:3,color:'#184c3c',lineDash:[7,5]})})
type Props={settings:Settings;criteria:Record<string,Metric>;selected:string;pick:(h:string)=>void;
 update:(s:Partial<Settings>)=>void;drawing:boolean;finish:(ring:XY[]|null)=>void;
 jump?:{center:XY;zoom:number};retry:number;again:()=>void}
export function ComfortMap(props:Props){
 const {settings,criteria,selected,drawing,retry}=props
 const {profile,metric,opacity}=settings
 const node=useRef<HTMLDivElement>(null)
 const [layers]=useState(()=>({land:makeLayer(1),cells:makeLayer(2),roads:makeLayer(3),names:makeLayer(4,true),pins:makeLayer(5,true),selection:makeLayer(6),polygon:makeLayer(7)}))
 const [map,setMap]=useState<Map>()
 const [frame,setFrame]=useState<{bbox:string;zoom:number}>()
 const [layersOpen,setOpen]=useState(false)
 const [loading,setLoading]=useState(false)
 const [issue,setIssue]=useState('')
 const [baseError,setBaseError]=useState(false)
 const draw=useRef<Draw|null>(null)
 const ref=useRef(props)
 ref.current=props
 useEffect(()=>{
   const m=new Map({target:node.current!,layers:Object.values(layers),controls:defaults({zoom:false,attribution:false}),
     view:new View({center:fromLonLat(settings.center),zoom:settings.zoom,minZoom:9,maxZoom:18,
      extent:[3170000,8250000,3500000,8500000],showFullExtent:true})})
   setMap(m)
   const view=m.getView()
   let timer=0
   function measure(){
     const box=view.calculateExtent(m.getSize())
     const zoom=view.getZoom()!
     setFrame({bbox:box.map(Math.round).join(','),zoom:Math.floor(zoom)})
     ref.current.update({center:toLonLat(view.getCenter()!),zoom})
   }
   m.on('moveend',measure)
   const resize=new ResizeObserver(()=>{m.updateSize();clearTimeout(timer);timer=window.setTimeout(measure,120)})
   resize.observe(node.current!)
   m.on('singleclick',e=>{
     if(ref.current.drawing||draw.current)return
     const f=m.forEachFeatureAtPixel(e.pixel,f=>f,{layerFilter:l=>l===layers.cells||l===layers.pins})
     ref.current.pick(f?.get('h3')||'')
   })
   m.on('pointermove',e=>{if(!e.dragging)node.current!.style.cursor=draw.current?'crosshair':
    m.hasFeatureAtPixel(e.pixel,{layerFilter:l=>l===layers.cells})?'pointer':'grab'})
   return ()=>{clearTimeout(timer);resize.disconnect();m.setTarget(undefined);m.dispose()}
 },[])
 useEffect(()=>{
   const jump=props.jump
   if(map&&jump){
     const view=map.getView()
     const [w,h]=map.getSize()!
     const center=fromLonLat(jump.center)
     if(ref.current.selected){
       const res=view.getResolutionForZoom(jump.zoom)
       if(innerWidth<=760)center[1]-=innerHeight*.28*res
       else center[0]+=Math.min(180,w*.25)*res
     }
     view.animate({center,zoom:jump.zoom,duration:230})
   }
 },[props.jump,map])
 useEffect(()=>{
   if(!frame)return
   const c=new AbortController()
   const timer=setTimeout(()=>request<object>('map/context?bbox='+frame.bbox+'&zoom='+frame.zoom,c.signal).then(data=>{
     if(c.signal.aborted)return
     const base=cartography(frame.zoom)
     for(const layer of [layers.land,layers.roads,layers.names])layer.getSource()!.clear()
     for(const f of format.readFeatures(data) as Feature[]){
       const key=f.get('layer')
       const text=key==='metro'||key==='label'
       f.setStyle(text?label(f.get('name'),key==='label'):base[key])
       const layer=text?layers.names:['water','park','residential'].includes(key)?layers.land:layers.roads
       layer.getSource()!.addFeature(f)
     }
     setBaseError(false)
   }).catch(()=>{if(!c.signal.aborted)setBaseError(true)}),80)
   return ()=>{clearTimeout(timer);c.abort()}
 },[frame,retry])
 useEffect(()=>{layers.cells.setOpacity(opacity/100)},[opacity])
 useEffect(()=>{
   const layer=layers.polygon.getSource()!
   layer.clear()
   if(profile.polygon){
     const f=new Feature(new Polygon([profile.polygon.map(pt=>fromLonLat(pt))]))
     f.setStyle(drawStyle);layer.addFeature(f)
   }
 },[profile.polygon])
 useEffect(()=>{
   if(!map||!drawing)return
   const d=new Draw({type:'Polygon',maxPoints:64,stopClick:true})
   draw.current=d
   map.addInteraction(d)
   const listener=d.on('drawend',e=>{
     const g=e.feature.getGeometry() as Polygon
     ref.current.finish(g.getCoordinates()[0].map(pt=>toLonLat(pt)))
   })
   return ()=>{unByKey(listener);map.removeInteraction(d);draw.current=null}
 },[map,drawing])
 useEffect(()=>{
   if(!frame||!map)return
   const source=layers.cells.getSource()!
   const pins=layers.pins.getSource()!
   const clear=()=>{source.clear();pins.clear();layers.selection.getSource()!.clear()}
   const c=new AbortController()
   const active=profile.rules.some(r=>r.enabled&&(r.weight>0||r.minimum!=null||r.maximum!=null))
   if(frame.zoom<11||(!metric&&!active)){
     clear();setLoading(false);setIssue(frame.zoom<11?'Приблизьте карту для просмотра оценок':'Включите критерии или выберите шаблон')
     return
   }
   setIssue('');setLoading(true)
   const timer=setTimeout(async()=>{
     try{
       const data=await request<object>('scoring/grid?bbox='+frame.bbox+(metric?'&metric='+metric:''),c.signal,profile)
       if(c.signal.aborted)return
       const features=format.readFeatures(data) as Feature[]
       clear()
       const styles=colors.map(color=>new Style({fill:fill(color),stroke:stroke('#ffffffe6',1.4)}))
       const symbols=['×','?','✓'].map(text=>new Style({text:new Text({text,font:'bold 17px sans-serif',
         fill:fill('#24322d'),stroke:stroke('white',3)})}))
       const marks:XY[]=[]
       const candidates=features.slice().sort((a,b)=>a.get('h3').localeCompare(b.get('h3')))
       for(const f of candidates){
         let v=f.get('score')
         const state=f.get('status')
         if(metric){
           const points=criteria[metric].points
           const x=f.get('value')
           const j=points.findIndex(([pos])=>x<=pos)
           if(x==null)v=null
           else if(j<=0)v=100*points[j===0?0:points.length-1][1]
           else{
             const [a,low]=points[j-1],[b,high]=points[j]
             v=100*(low+(high-low)*(x-a)/(b-a))
           }
         }
         const i=!metric&&state==='rejected'?5:!metric&&state==='eligible'&&v===null?7:
           v===null||(!metric&&state!=='eligible')?6:cuts.filter(t=>v>=t).length
         f.setStyle(styles[i])
         if(i>4){
           const marker=new Feature({geometry:new Point(getCenter(f.getGeometry()!.getExtent())),h3:f.get('h3')})
           marker.setStyle(symbols[i-5]);pins.addFeature(marker)
         }
         if(!metric&&i<5&&marks.length<24){
           const pt=(f.getGeometry() as Polygon).getInteriorPoint?.().getCoordinates()
           if(!pt)continue
           const px=map.getPixelFromCoordinate(pt)
           const [w,h]=map.getSize()!
           if(!px||px[0]<65||px[0]>w-85||px[1]<95||px[1]>h-105||marks.some(p=>Math.hypot(p[0]-px[0],p[1]-px[1])<172))continue
           const marker=new Feature({geometry:new Point(pt.slice(0,2)),h3:f.get('h3')})
           marker.setStyle(scorePin(Math.round(v)));pins.addFeature(marker);marks.push(px)
         }
       }
       source.addFeatures(features)
       const chosen=features.find(f=>f.get('h3')===ref.current.selected)
       if(chosen){const copy=chosen.clone();copy.setStyle(outline);layers.selection.getSource()!.addFeature(copy)}
       if(!features.length)setIssue('В этом окне нет выбранных территорий')
     }catch(e){if(!c.signal.aborted){clear();setIssue(e instanceof TypeError?'Нет связи с картой':(e as Error).message)}}
     finally{if(!c.signal.aborted)setLoading(false)}
   },250)
   return ()=>{clearTimeout(timer);c.abort()}
 },[frame,profile,metric,retry,map])
 useEffect(()=>{
   const s=layers.selection.getSource()!
   s.clear()
   const feature=layers.cells.getSource()!.getFeatures().find(f=>f.get('h3')===selected)
   if(feature){
     const copy=feature.clone();copy.setStyle(outline);s.addFeature(copy)
     if(map&&!map.getView().getAnimating()){
       const [w,h]=map.getSize()!
       const center=getCenter(feature.getGeometry()!.getExtent())
       const pixel=map.getPixelFromCoordinate(center)
       if(innerWidth<=760||pixel[0]>w-450){
         map.getView().centerOn(center,[w,h],innerWidth<=760?[w/2,h*.2]:[(w-410)/2,h/2])
       }
     }
   }
 },[selected])
 const change=(delta:number)=>{
   const view=map!.getView()
   view.animate({zoom:view.getZoom()!+delta,duration:170})
 }
 const def=criteria[metric]
 const [list,setList]=useState(false)
 return <div className="map-wrap">
   <div ref={node} className="map" tabIndex={0} aria-label="Карта. Стрелки перемещают, плюс и минус меняют масштаб. Enter выбирает ячейку в центре."
      onKeyDown={e=>{
        if(e.key==='Escape'){setList(false);setOpen(false)}
        if(e.key==='Enter'&&map&&!drawing){
          const center=map.getView().getCenter()!
          const f=layers.cells.getSource()!.getFeaturesAtCoordinate(center)[0]
          if(f)props.pick(f.get('h3'))
          else setIssue('В центре нет ячейки. Переместите карту стрелками.')
        }
      }}/>
   {!drawing&&<div className="metric pop" onKeyDown={e=>{if(e.key==='Escape')setList(false)}}>
     <button aria-expanded={list} onClick={()=>setList(!list)}><span className="swatch"/>{def?.label||'Общий рейтинг'}<ChevronDown/></button>
     {list&&<div className="menu">{['',...Object.keys(criteria)].map(k=><button key={k} onClick={()=>{props.update({metric:k});setList(false)}}>
       {k?criteria[k].label+' · '+criteria[k].unit:'Общий рейтинг'}{k===metric&&<Check/>}</button>)}</div>}
   </div>}
   <div className="map-tools" onKeyDown={e=>{if(e.key==='Escape')setOpen(false)}}>
     <button aria-label="Слои карты" aria-expanded={layersOpen} onClick={()=>setOpen(!layersOpen)}><Layers/></button>
     {layersOpen&&<div className="layer-box pop"><b>Слои карты</b>
      <label>Прозрачность · {100-opacity}%<input type="range" min="0" max="90" value={100-opacity} onChange={e=>props.update({opacity:100-Number(e.target.value)})}/></label>
      <label><input type="checkbox" checked={profile.residential_only} onChange={e=>props.update({profile:{...profile,residential_only:e.target.checked}})}/> С жилыми зданиями</label>
     </div>}
     <div className="zoom"><button aria-label="Приблизить" onClick={()=>change(1)}><Plus/></button><button aria-label="Отдалить" onClick={()=>change(-1)}><Minus/></button></div>
     <button aria-label="Исходный вид" onClick={()=>map!.getView().animate({center:fromLonLat(home),zoom:initialZoom,duration:200})}><LocateFixed/></button>
   </div>
   {drawing?<div className="drawing pop"><span>Отметьте вершины и замкните контур</span><button aria-label="Убрать точку" onClick={()=>draw.current?.removeLastPoint()}><Undo2/></button><button onClick={()=>props.finish(null)} aria-label="Отменить рисование"><X/></button></div>:
     <div className="legend pop"><div><b>{metric?def.label+' · '+def.unit:'Соответствие'}</b><span>{metric?'По выбранному признаку':'0–100'}</span></div>
      <div className="scale">{colors.slice(0,5).map(color=><i style={{background:color}} key={color}/>)}</div>
      <div>{metric?<><span>{def.points[def.direction==='maximize'?0:def.points.length-1][0]}</span><span>{def.points[def.direction==='maximize'?def.points.length-1:0][0]}</span></>:
       <><span>0</span>{cuts.map(v=><span key={v}>{v}</span>)}<span>100</span></>}</div>
      <div className="legend-notes">{!metric&&<span>× Не подходит</span>}<span>? Мало данных</span></div>
      {!metric&&!profile.rules.some(r=>r.enabled&&r.weight>0)&&<div>✓ Условия выполнены без балла</div>}
     </div>}
   <div className="map-status" role="status">{loading?'Обновляем карту…':issue|| (baseError?'Не удалось загрузить подложку':'')}
    {(baseError||issue.includes('сервис')||issue.includes('связи'))&&<button onClick={props.again}>Повторить</button>}</div>
   <div className="attribution"><a href="https://www.openstreetmap.org/copyright">© OpenStreetMap</a> · <a href="https://esa-worldcover.org/en/data-access">ESA WorldCover 2021</a></div>
 </div>
}
