import districts from '../../../configs/cities/spb-districts.json'
export type XY=number[]
export type Rule={feature:string;unit:string;weight:number;enabled:boolean;minimum:number|null;maximum:number|null;curve:string;params:number[]}
export type Profile={rules:Rule[];areas:string[];district:number|null;polygon:XY[]|null;residential_only:boolean;min_coverage:number;exclude_central?:boolean}
export type Metric={id:string;unit:string;label:string;limits:string;family:string;direction:string;points:number[][];maximum:number|null}
export type Catalog={criteria:Record<string,Metric>;defaults:Profile;demos:{name:string;profile:Profile}[]}
export type Result={h3:string;areas:string[];nearby:string|null;origin:XY;score:number|null;coverage:number|null;status:string;
   strengths:string[];weaknesses:string[];walk:Record<string,number|null>;missing:string[]}
export type Detail=Result&{run:string;required:string;values:Record<string,number|null>;reasons:Record<string,string>;criteria:(Rule&{value:number|null;utility:number|null;
   contribution:number|null;source:string;date:string;check:string|null;flags:string[];reason:string|null})[]}
export type Summary={total:number;ranked:number;statuses:Record<string,number>;top:Result[]}
export type Saved=Pick<Result,'h3'|'areas'|'nearby'|'origin'>
export type Settings={profile:Profile;template:string;metric:string;opacity:number;saved:Saved[];center:XY;zoom:number}
export const storageKey='lifemap.v2'
export const allAreas=['spb','murino','kudrovo']
export const home=[30.326,59.948]
export const initialZoom=13.35

export function makeRule(metric:Metric):Rule{
 return {feature:metric.id,unit:metric.unit,weight:3,enabled:true,maximum:null,minimum:null,curve:'default',params:[]}
}
export function defaults(c:Catalog):Settings{
 return {profile:{...c.defaults,rules:['entrance_min','grocery_min','green','park_min'].map(id=>makeRule(c.criteria[id]))},
 template:'base',metric:'',opacity:62,saved:[],center:home,zoom:initialZoom}
}
export function restore(c:Catalog){
 const d=defaults(c)
 try{
   const v=JSON.parse(localStorage.getItem(storageKey)||'null')
   if(v&&Array.isArray(v.saved)&&Array.isArray(v.center)&&Number.isFinite(v.zoom)&&
      Array.isArray(v.profile?.rules)&&v.profile.rules.every((r:Rule)=>c.criteria[r.feature])&&
      (!v.metric||c.criteria[v.metric]))return v as Settings
 }catch{/* Страница работает и без хранилища. */}
 return d
}
export function locationName(p:Saved){
 return p.nearby||p.areas.join(', ')
}
export function areaName(p:Profile){
 if(p.exclude_central)return 'Петербург без Центрального района'
 if(p.areas.length===2&&!p.areas.includes('spb'))return 'Мурино и Кудрово'
 if(p.polygon)return 'Своя область'
 if(p.district)return territories.find(t=>t.id===p.district)?.name
 return territories.find(t=>t.id===(p.areas.length===1?p.areas[0]:'all'))?.name
}
export const territories:{id:string|number;name:string;center:XY;zoom:number}[]=[
 {id:'all',name:'Весь регион',center:home,zoom:initialZoom},
 {id:'spb',name:'Санкт-Петербург',center:home,zoom:initialZoom},
 {id:'murino',name:'Мурино',center:[30.435,60.055],zoom:14.1},
 {id:'kudrovo',name:'Кудрово',center:[30.511,59.907],zoom:14.2},
 {id:'suburbs',name:'Мурино и Кудрово',center:[30.48,60.005],zoom:11.5},
 {id:'outer',name:'Петербург без Центрального района',center:home,zoom:12.5},
 ...districts.map(d=>({...d,zoom:13})),
 {id:1197807,name:'Округ Купчино',center:[30.377,59.86],zoom:14}
]
