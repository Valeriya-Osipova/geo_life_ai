import {useEffect, useRef, useState} from 'react'
import {createRoot} from 'react-dom/client'
import Map from 'ol/Map'
import View from 'ol/View'
import VectorLayer from 'ol/layer/Vector'
import VectorSource from 'ol/source/Vector'
import ImageLayer from 'ol/layer/Image'
import ImageStatic from 'ol/source/ImageStatic'
import GeoJSON from 'ol/format/GeoJSON'
import {fromLonLat} from 'ol/proj'
import {ScaleLine, defaults} from 'ol/control'
import {Style, Fill, Stroke, Circle} from 'ol/style'
import {catalog, keys, places, type Key} from './catalog'
import {Analytics} from './Analytics'
import LayerGroup from 'ol/layer/Group'
import 'ol/ol.css'
import './style.css'

const group = (k:Key) => ['boundary','poi_buffer','graph_buffer'].includes(k)
const minZoom = (k:Key) => group(k)||k==='cover'?0:k==='water'||k==='park'?10:
  ['road','industrial','metro','entrance'].includes(k)?12:k==='foot'||k==='parking'?15:14
const styles = Object.fromEntries(keys.map((k,i)=>{
  const color=catalog[k][1]
  const line=k==='road'||k==='foot'
  return [k,new Style({
    zIndex:i,
    stroke:new Stroke({color,width:group(k)?2:line?1.5:1,lineDash:k.includes('buffer')?[7,5]:undefined}),
    fill:group(k)?undefined:new Fill({color:color+(i<4?'b9':'66')}),
    image:new Circle({radius:5,fill:new Fill({color}),stroke:new Stroke({color:'#fff',width:1.6})})
  })]
}))

function App(){
 const node=useRef<HTMLDivElement>(null)
 const [map,setMap]=useState<Map|null>(null)
 const [mode,setMode]=useState('base')
 const base=useRef(new LayerGroup())
 const [zoom,setZoom]=useState(16)
 const [enabled,setEnabled]=useState<Key[]>(['boundary','water','park','residential','road','metro','entrance','stop','grocery','pharmacy','school'])
 const [status,setStatus]=useState('Загрузка…')
 const [feature,setFeature]=useState<Record<string,unknown>>()
 const [counts,setCounts]=useState<Record<string,number>>({})
 useEffect(()=>{
   const m=new Map({target:node.current!,controls:defaults().extend([new ScaleLine()]),
     view:new View({center:fromLonLat([30.349,59.932]),zoom:16,minZoom:8,maxZoom:19})})
   m.addLayer(base.current)
   setMap(m)
   return ()=>m.setTarget(undefined)
 },[])
 useEffect(()=>{
   if(!map || mode!=='base'){setFeature(undefined);return}
   const click=map.on('singleclick',e=>{
     const hit=map.forEachFeatureAtPixel(e.pixel,f=>f,{hitTolerance:4})
     if(!hit){setFeature(undefined);return}
     const {geometry,...properties}=hit.getProperties()
     setFeature(properties)
   })
   return ()=>map.un('singleclick',click.listener)
 },[map,mode])
 useEffect(()=>{
   if(!map)return
   const m=map, view=m.getView()
   let controller:AbortController|undefined
   const load=async()=>{
     controller?.abort()
     controller=new AbortController()
     const signal=controller.signal
     const z=Math.floor(view.getZoom()!)
     setZoom(z)
     const extent=view.calculateExtent(m.getSize())
     const bbox=extent.join(',')
     const active=enabled.filter(k=>k!=='cover'&&z>=minZoom(k))
     setStatus('Загрузка…')
     try{
       const response=await fetch('/api/features?bbox='+bbox+'&zoom='+z+'&layers='+active.join(','),{signal})
       if(!response.ok) throw Error()
       const data=await response.json()
       if(signal.aborted)return
       const features=new GeoJSON().readFeatures(data,{featureProjection:'EPSG:3857'})
       const layers=base.current.getLayers()
       layers.clear()
       if(enabled.includes('cover')){
         const source=new ImageStatic({url:'/api/cover?bbox='+bbox,imageExtent:extent,projection:'EPSG:3857'})
         source.on('imageloaderror',()=>{if(!signal.aborted)setStatus('Ошибка WorldCover')})
         layers.push(new ImageLayer({source,opacity:0.72}))
       }
       layers.push(new VectorLayer({source:new VectorSource({features}),style:f=>styles[f.get('category')]}))
       setCounts(data.counts)
       setStatus(features.length.toLocaleString('ru')+' объектов'+(data.truncated.length?' · лимит, приблизьте карту':''))
     }catch{if(!signal.aborted){base.current.getLayers().clear();setCounts({});setStatus('Ошибка API · проверьте подключение')}}
   }
   m.on('moveend',load)
   void load()
   return ()=>{controller?.abort();m.un('moveend',load)}
 },[enabled,map])
 return <main>
  <aside className={mode==='score'?'personal':''}><h1>⬡ LifeMap <em>AI</em></h1><p>Санкт-Петербург · OSM 24.12.2026</p>
  <nav>{places.map(([name,x,y])=><button key={name} onClick={()=>{
    setFeature(undefined)
    map!.getView().animate({center:fromLonLat([x,y]),zoom:16,duration:280})
  }}>{name}</button>)}<button onClick={()=>map!.getView().animate({center:fromLonLat([30.2,59.97]),zoom:9,duration:300})}>Обзор</button></nav>
  {map&&<Analytics map={map} mode={mode} setMode={setMode}/>}
  {mode!=='score'&&<><h2>Слои <small>масштаб {zoom}</small></h2>
  <section>{[...keys.slice(18),...keys.slice(0,18)].map(k=>
    <label key={k}><input type="checkbox" checked={enabled.includes(k)} onChange={()=>setEnabled(v=>v.includes(k)?v.filter(x=>x!==k):[...v,k])}/>
    <i style={{background:catalog[k][1]}}/>{catalog[k][0]}
    <small>{zoom<minZoom(k)?'от z'+minZoom(k):counts[k]}</small></label>)}</section>
  <footer data-status>{status}</footer></>}
  <small style={{paddingBottom:10}}>Мурино и Кудрово · контуры OSM place</small>
  </aside>
  <article><div id="map" ref={node}/>
    {enabled.includes('cover')&&<div className="raster"><b>WorldCover 2021</b> · 🟩 растительность · 🟧 застройка · 🟦 вода</div>}
    {feature&&<div className="info"><button onClick={()=>setFeature(undefined)}>×</button>
       <strong>{catalog[feature.category as Key][0]}</strong>
       {Object.entries(feature).filter(([k,v])=>v!=null&&k!=='category').map(([k,v])=>
        <div key={k}>{k} · {String(v)}</div>)}</div>}
    <div className="credit"><a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>
    {(enabled.includes('cover')||mode==='grid'||mode==='score')&&<> · <a href="https://esa-worldcover.org/en/data-access">© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium</a> · классы сгруппированы · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></>}</div>
  </article>
 </main>
}
createRoot(document.getElementById('root')!).render(<App/>)
