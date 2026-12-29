import {useEffect,useState} from 'react'
export async function request<T>(path:string,signal:AbortSignal,body?:unknown):Promise<T>{
 const res=await fetch('/api/'+path,{signal,cache:'no-store',...(body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})})
 if(!res.ok){
   if(res.status===422)throw Error('Проверьте границы условий и область поиска.')
   if(res.status===404)throw Error('Место вне выбранной области или фильтра жилья.')
   if(res.status===413)throw Error('Приблизьте карту, чтобы увидеть оценки.')
   throw Error('Сервис временно недоступен.')
 }
 return res.json()
}
export function useRequest<T>(path:string,body:unknown,retry:number,delay=250){
 const [state,set]=useState<{data?:T;pending:boolean;error?:string}>({pending:true})
 useEffect(()=>{
   if(!path){set({pending:false});return}
   const controller=new AbortController()
   const signal=controller.signal
   set({pending:true})
   const timer=setTimeout(()=>request<T>(path,signal,body).then(data=>{
     if(!signal.aborted)set({data,pending:false})
   }).catch(e=>{if(!signal.aborted)set({pending:false,error:e instanceof TypeError?'Нет связи с сервисом.':e.message})}),delay)
   return ()=>{clearTimeout(timer);controller.abort()}
 },[path,body,retry,delay])
 return state
}
