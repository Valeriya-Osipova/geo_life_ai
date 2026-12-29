import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'

const root='http://127.0.0.1:8015/'
const browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL||'msedge'})
try{
 for(const width of [1440,390]){
   const page=await browser.newPage({viewport:{width,height:width===390?844:900},hasTouch:width===390})
   page.setDefaultTimeout(7000)
   const errors=[],turns=[]
   page.on('pageerror',err=>errors.push(err.message))
   const button=name=>page.getByRole('button',{name,exact:true})
   const message=page.getByLabel('Сообщение ассистенту')
   await page.route('**/api/ai/status',r=>r.fulfill({json:{enabled:true}}))
   let fail=true
   await page.route('**/api/ai/chat',async r=>{
     const job=r.request().postDataJSON()
     turns.push(job)
     const data={answer:{intent:'clarify',question:'Что важнее?',features:[]},profile:null,relaxed:[],
       summary:null,detail:null,usage:{input:120,output:40,cached:0,usd:.001,session_usd:.002}}
     if(job.message==='Метро'){
       data.applied=true
       data.profile=structuredClone(job.profile)
       data.profile.areas=['murino']
       data.profile.rules[0].maximum=15
       data.answer={intent:'proposal',features:[],guidance:'Метро до 15 минут.'}
     }else if(job.message==='Почему?'){
       const score=async path=>(await page.request.post(root+'api/scoring/'+path,{data:job.profile})).json()
       data.summary=await score('top?grouped=true&limit=3')
       data.detail=await score('cell/'+data.summary.top[0].h3)
       data.answer={intent:'explain',features:['entrance_min']}
     }else if(job.message==='Убрать'){
       data.profile=structuredClone(job.profile)
       data.profile.rules.shift()
       data.relaxed=['entrance_min']
       data.applied=true
       data.answer={intent:'clarify',question:'Ослабить условие?',features:[]}
     }else if(job.message==='Ошибка'&&fail){fail=false;return r.fulfill({status:502})}
     else if(job.message==='Стоп'){await new Promise(resolve=>setTimeout(resolve,900))}
     else if(job.message==='Лимит')return r.fulfill({status:402})
     await r.fulfill({json:data}).catch(()=>{})
   })
   await page.goto(root)
   if(width===390)await button('Предпочтения').click()
   await button('AI-ассистент').click()
   async function send(text){await message.fill(text);await button('Отправить').click()}
   await send('Рядом')
   await page.getByText('Что важнее?').waitFor()
   const saved=()=>page.evaluate(()=>JSON.parse(localStorage['lifemap.v2']).profile)
   assert.equal((await saved()).rules[0].maximum,null)
   const grid=page.waitForResponse(r=>r.url().includes('scoring/grid')&&r.request().postDataJSON().areas[0]==='murino'&&r.ok())
   await send('Метро')
   await grid
   assert(turns[1].history.includes('Ассистент: Что важнее?'))
   assert(turns[1].automatic)
   assert.equal((await saved()).rules[0].maximum,15)
   await button('Вручную').click()
   await page.getByLabel('Важность · Метро').fill('5')
   await button('AI-ассистент').click()
   await send('Почему?')
   await button('Открыть место').waitFor()
   assert.equal(turns.at(-1).profile.rules.find(r=>r.feature==='entrance_min').weight,5)
   assert(await page.locator('.scroll').evaluate(el=>el.scrollWidth<=el.clientWidth))
   await button('Открыть место').click()
   await button('Обсудить с ассистентом').click()
   await send('Убрать')
   await page.getByText('Ослабить условие?').waitFor()
   assert(turns.at(-1).selected)
   assert.equal((await saved()).rules.find(r=>r.feature==='entrance_min').maximum,15)
   assert.equal(await page.locator('.chat .proposal').count(),0)
   await button('Вручную').click()
   await page.getByLabel('Важность · Метро').fill('2')
   await button('AI-ассистент').click()
   const beforeFailure=await saved()
   await send('Ошибка')
   await button('Повторить запрос').waitFor()
   assert.deepEqual(await saved(),beforeFailure)
   await button('Повторить запрос').click()
   await message.waitFor()
   await page.getByText('Что важнее?').last().waitFor()
   assert.equal(turns.at(-1).profile.rules.find(r=>r.feature==='entrance_min').weight,2)
   await send('Стоп')
   await button('Обработка · Остановить').click()
   await button('Новый поиск').click()
   await page.waitForFunction(()=>JSON.parse(localStorage['lifemap.v2']).profile.rules.length===0)
   assert.deepEqual((await saved()).areas,['spb','murino','kudrovo'])
   await button('Отменить изменение').click()
   await page.waitForFunction(()=>JSON.parse(localStorage['lifemap.v2']).profile.rules.length>0)
   assert.deepEqual(await saved(),beforeFailure)
   await button('Новый поиск').click()
   await send('Лимит')
   await page.getByText(/Ассистент на паузе/).waitFor()
   assert.deepEqual(turns.at(-1).history,[])
   assert.notEqual(turns.at(-1).session,turns[0].session)
   assert(await message.isDisabled())
   await button('Вручную').click()
   await page.getByLabel('Метро',{exact:true}).check()
   assert(await page.getByLabel('Важность · Метро').isEnabled())
   assert.deepEqual(errors,[])
   console.log('Offline chat, map and manual settings OK',width)
   await page.close()
 }
}finally{await browser.close()}
