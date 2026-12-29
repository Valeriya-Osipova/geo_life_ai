import {useEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Settings2,Heart,MapPin,ChevronDown,PanelLeftClose,SlidersHorizontal,Sparkles,ArrowRight,ArrowLeft,Check,CircleHelp,Settings as Gear,MapPinned,Pentagon,X,RefreshCw} from 'lucide-react'
import 'ol/ol.css'
import '@fontsource-variable/manrope/index.css'
import './product.css'
import {defaults,restore,storageKey,allAreas,areaName,territories,type Settings,type Catalog,type Detail,type Summary,type Saved,type XY} from './model'
import {request,useRequest} from './client'
import {ComfortMap} from './ComfortMap'
import {Preferences,Assistant} from './Preferences'
import {Chat,useChat} from './Chat'
import {Card,List} from './Places'

const panels={prefs:'Предпочтения',best:'Лучшие места',saved:'Избранное',settings:'Настройки',help:'Как это работает'}
type Panel=keyof typeof panels
function Brand(){return <div className="brand">
 <svg viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="13" fill="#23664f"/>
 <path d="M20 33C16 29 9 22 9 16.8a11 11 0 1 1 22 0C31 22 24 29 20 33Z" fill="#fff"/>
 <path d="M15 22Q12 11 26 11Q28 24 17 23L24 14L14 25" fill="#33785c"/></svg>
 LifeMap <span>AI</span></div>}
function Workspace({catalog}:{catalog:Catalog}){
 const [s,set]=useState(()=>restore(catalog))
 const [panel,setPanel]=useState<Panel>('prefs')
 const [open,expand]=useState(!matchMedia('(max-width: 760px)').matches)
 const [ai,setAI]=useState(false)
 const [area,menu]=useState(false)
 const [drawing,draw]=useState(false)
 const [selected,pick]=useState('')
 const [jump,move]=useState<{center:XY;zoom:number}>()
 const [retry,bump]=useState(0)
 const [warning,warn]=useState('')
 const [online,connect]=useState(navigator.onLine)
 const [storageFault,fault]=useState(false)
 const scroll=useRef<HTMLDivElement>(null)
 const {profile,saved}=s
 const chat=useChat(s,selected,update,move)
 const top=useRequest<Summary>('scoring/top?grouped=true&limit=6',profile,retry)
 const detail=useRequest<Detail>(selected?'scoring/cell/'+selected:'',profile,retry,60)
 const again=()=>bump(v=>v+1)
 function update(patch:Partial<Settings>){
   if(patch.profile){warn('');if(patch.profile!==profile)pick('')}
   set(prev=>({...prev,...patch}))
 }
 function show(p:Panel){
   setPanel(p);expand(true);menu(false);if(p!=='prefs')pick('');setAI(false);scroll.current?.scrollTo(0,0)
 }
 function focus(h:string){
   pick(h);menu(false)
   if(h&&matchMedia('(max-width: 760px)').matches)expand(false)
 }
 function toggle(item:Saved){
   const {h3,origin,nearby,areas}=item
   update({saved:saved.some(v=>v.h3===h3)?saved.filter(v=>v.h3!==h3):[{h3,origin,nearby,areas},...saved]})
 }
 const go=(item:Saved)=>{move({center:item.origin,zoom:15.7});focus(item.h3)}
 useEffect(()=>{
   try{localStorage.setItem(storageKey,JSON.stringify(s))}catch{fault(true)}
 },[s])
 useEffect(()=>{
   function key(e:KeyboardEvent){
     if(e.key==='Escape'){draw(false);menu(false);pick('');warn('')}
   }
   function offline(){connect(false)}
   function online(){connect(true);again()}
   window.addEventListener('keydown',key);window.addEventListener('offline',offline);window.addEventListener('online',online)
   return ()=>{window.removeEventListener('keydown',key);window.removeEventListener('offline',offline);window.removeEventListener('online',online)}
 },[])
 function territory(t:typeof territories[number]){
   update({profile:{...profile,exclude_central:t.id==='outer',areas:t.id==='suburbs'?['murino','kudrovo']:
     typeof t.id==='number'||t.id==='outer'?['spb']:t.id==='all'?allAreas:[t.id],
     polygon:null,district:typeof t.id==='number'?t.id:null}})
   menu(false);move({center:t.center,zoom:t.zoom});draw(false)
 }
 async function finish(ring:XY[]|null){
   draw(false)
   if(!ring)return
   const next={...profile,polygon:ring,areas:allAreas,district:null,exclude_central:false}
   try{
     await request('scoring/validate',new AbortController().signal,next)
     update({profile:next})
   }catch{warn('Не удалось применить область. Проверьте соединение и нарисуйте контур без пересечений.')}
 }
 const common={catalog,settings:s,update}
 const cards={catalog,toggle,saved}
 const active=profile.rules.some(r=>r.enabled&&(r.weight>0||r.minimum!=null||r.maximum!=null))
 const data=top.data
 const reason=!active?'Включите хотя бы один критерий.':!data?.total?'В выбранной области нет ячеек с заданным фильтром.':
   data.statuses.rejected?'Нет подходящих мест. Обязательные условия исключили '+data.statuses.rejected+' ячеек. Проверьте границы условий.':
   (data.statuses.unknown_required||data.statuses.incomplete)?'Недостаточно данных, чтобы проверить условия или рассчитать рейтинг.':'Для рейтинга нужен хотя бы один положительный вес.'
 return <div className="app">
   <header><Brand/><div className="areas">
     <button className="area-btn" aria-expanded={area} onClick={()=>menu(!area)}><MapPin/><span>{areaName(profile)==='Весь регион'?'Петербург и пригороды':areaName(profile)}</span><ChevronDown/></button>
     {area&&<div className="area-menu menu">
       <strong>Где искать</strong>
       {territories.map(t=><button key={t.id} onClick={()=>territory(t)}>{t.name}{t.name===areaName(profile)&&<Check/>}</button>)}
       <button onClick={()=>{draw(true);expand(false);pick('');menu(false);warn('')}}><Pentagon/> Нарисовать область</button>
       <button onClick={()=>territory(territories[0])}><RefreshCw/> Сбросить область</button>
     </div>}
   </div>
   <nav><button aria-label="Избранное" onClick={()=>show('saved')}><Heart/><span>Избранное</span>{saved.length>0&&<b>{saved.length}</b>}</button>
   <button aria-label="Настройки" onClick={()=>show('settings')}><Gear/></button>
   <button aria-label="Справка" onClick={()=>show('help')}><CircleHelp/></button></nav>
   </header>
   <main className={open?'opened':''}>
    {open&&<aside aria-label={panels[panel]}>
     <div className="panel-title">
       {panel!=='prefs'&&<button aria-label="Назад" onClick={()=>show('prefs')}><ArrowLeft/></button>}
       <h2>{panels[panel]}</h2><button aria-label="Свернуть панель" onClick={()=>expand(false)}><PanelLeftClose/></button>
     </div>
     {panel==='prefs'&&<div className="tabs"><button aria-pressed={!ai} onClick={()=>setAI(false)}><SlidersHorizontal/>Вручную</button>
       <button aria-pressed={ai} onClick={()=>setAI(true)}><Sparkles/>AI-ассистент</button></div>}
     <div className="scroll" ref={scroll}>
       {panel==='prefs'&&(ai?chat.enabled?<Chat {...common} chat={chat} go={go} move={move}/>:<Assistant {...common}/>:<Preferences {...common}/>)}
       {panel==='best'&&<>
         <p>{top.pending?'Обновляем рекомендации…':data?.ranked?'Подходит '+data.ranked.toLocaleString('ru')+' из '+data.total.toLocaleString('ru')+' ячеек. Показываем места на расстоянии друг от друга.':top.error||reason}</p>
         {data&&<List {...cards} items={data.top} go={go}/>}
       </>}
       {panel==='saved'&&<>
          <p>{saved.length?'Сохранено в этом браузере. Рейтинг пересчитывается по текущим предпочтениям.':'Здесь появятся места, которые вы отметите сердцем.'}</p>
          <List {...cards} items={saved} go={go}/></>}
       {panel==='settings'&&<div className="settings">
         <label className="switch">Только с жилыми зданиями<input type="checkbox" checked={profile.residential_only} onChange={e=>update({profile:{...profile,residential_only:e.target.checked}})}/></label>
         <label>Минимальная полнота · {profile.min_coverage}%<input type="range" min="0" max="100" step="5" value={profile.min_coverage} onChange={e=>update({profile:{...profile,min_coverage:Number(e.target.value)}})}/></label>
         <p>Это доля доступных данных с учётом весов. По умолчанию порог равен 80%.</p>
         <button className="link" onClick={()=>{if(confirm('Сбросить настройки и избранное на этом устройстве?')){
           const d=defaults(catalog);chat.clear();pick('');set(d);move({center:d.center,zoom:d.zoom});show('prefs');warn('')
         }}}>Сбросить настройки и избранное</button>
       </div>}
       {panel==='help'&&<>
         <p>Выберите территорию и укажите, что важно рядом с домом. Нажмите на шестиугольник, чтобы увидеть расчёт. Числа на карте — оценки отдельных ячеек.</p>
         <p>Весь регион включает Санкт-Петербург, Мурино и Кудрово. Для своей области выберите от 3 до 64 точек. Область проверяется по точке начала маршрутов в ячейке.</p>
         <p>Рейтинг от 0 до 100 показывает совпадение с вашими пожеланиями. Оценка 100 не гарантирует комфорт. Чем больше вес, тем сильнее влияние критерия. Пропуски не заменяются нулём.</p>
         <p>Непроверенные и нарушенные обязательные условия исключают ячейку из рекомендаций. Растительность показана по снимкам 2021 года.</p>
         <p>© OpenStreetMap contributors · ODbL. © ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium · CC BY 4.0.</p>
         <a href="#diagnostics">Диагностическая карта</a></>}
     </div>
     {panel==='prefs'&&<div className="panel-foot"><button className="primary" onClick={()=>show('best')}><MapPinned/>Лучшие места<ArrowRight/></button></div>}
    </aside>}
    <ComfortMap {...common} criteria={catalog.criteria} selected={selected} pick={focus} drawing={drawing} finish={finish} jump={jump} retry={retry} again={again}/>
    {!open&&!drawing&&!selected&&<button className="expand pop" onClick={()=>show('prefs')}><Settings2/>Предпочтения</button>}
    {selected&&detail.data&&!(ai&&open&&matchMedia('(max-width: 760px)').matches)&&<Card {...cards} item={detail.data} close={()=>pick('')} metric={s.metric}
      ask={chat.enabled?()=>{show('prefs');setAI(true)}:undefined}/>}
    {selected&&detail.error&&<div className="detail pop">{detail.error}<button onClick={()=>pick('')} aria-label="Закрыть карточку"><X/></button><button onClick={again}>Повторить</button></div>}
    {(!online||warning||top.error||storageFault)&&<div className="toast pop" role="alert">
      {!online?'Нет соединения':warning||top.error||'Браузер заблокировал сохранение'}
      {warning?<button aria-label="Закрыть" onClick={()=>warn('')}><X/></button>:<button onClick={again}>Повторить</button>}
    </div>}
   </main>
 </div>
}
function App(){
 const [retry,set]=useState(0)
 const c=useRequest<Catalog>('scoring/criteria',undefined,retry,0)
 if(c.data)return <Workspace catalog={c.data}/>
 return <div className="loading"><Brand/>{c.error?<><p>{c.error}</p><button className="primary" onClick={()=>set(retry+1)}>Повторить</button></>:'Загружаем карту…'}</div>
}
createRoot(document.getElementById('root')!).render(<App/>)
