import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
import {mkdir} from 'node:fs/promises'
const out='../docs/screenshots'
await mkdir(out,{recursive:true})
const browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL||'msedge',headless:true})
const root='http://127.0.0.1:8015/'
const errors=[]
async function settle(page){
 await page.waitForLoadState('networkidle')
 await page.waitForFunction(()=>!document.querySelector('.map-status')?.textContent?.includes('Обновляем'))
 await page.waitForTimeout(350)
}
async function shot(page,name){
 await settle(page)
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 await page.screenshot({path:out+'/'+name+'.png'})
}
try{
 for(const [width,height] of [[1440,900],[390,844],[768,1024],[1280,720],[1920,1080]]){
   const page=await browser.newPage({viewport:{width,height},hasTouch:width<=768})
   page.on('pageerror',e=>{errors.push(e.message);console.log(e.message)})
   page.on('response',r=>{if(r.status()>=400)console.log(r.status(),r.url())})
   const firstGrid=page.waitForResponse(r=>r.url().includes('scoring/grid')&&r.ok(),{timeout:15000})
   // Exercise the disabled state even when the local server has AI configured.
   await page.route('**/api/ai/status',r=>r.fulfill({json:{enabled:false}}))
   await page.goto(root)
   await page.locator('.map canvas').first().waitFor({timeout:8000})
   await shot(page,'map-'+width)
   console.log(width,await page.locator('.map-status').innerText())
   assert.equal(await page.locator('.map-status').innerText(),'')
   const contrast=await page.evaluate(()=>{
     function lum(value){
       const rgb=value.match(/\d+/g).slice(0,3).map(n=>Number(n)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4)
       return .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2]
     }
     return ['.brand','.legend b','.legend-notes','.primary','.section-title button','.expand'].flatMap(sel=>{
       const el=document.querySelector(sel)
       if(!el)return []
       const css=getComputedStyle(el)
       const l=lum(css.color),bg=css.backgroundColor==='rgba(0, 0, 0, 0)'?1:lum(css.backgroundColor)
       return [(Math.max(l,bg)+.05)/(Math.min(l,bg)+.05)]
     })
   })
   assert(Math.min(...contrast)>=4.5)
   const button=name=>page.getByRole('button',{name,exact:true})
   const grid=()=>page.waitForResponse(r=>r.url().includes('scoring/grid')&&r.ok(),{timeout:8000})
   const panel=()=>page.locator('aside')
   page.setDefaultTimeout(7500)
   await page.keyboard.press('Tab')
   assert(await page.evaluate(()=>document.activeElement.matches(':focus-visible')))
   if(width===390)await button('Предпочтения').click()
   assert(await panel().isVisible())
   assert(await panel().evaluate(el=>el.scrollWidth<=el.clientWidth))
   await button('AI-ассистент').click()
   assert(await page.getByLabel('Сообщение ассистенту').isDisabled())
   await button('Вручную').click()
   if(width===1440||width===390){
     const slider=page.getByLabel('Важность · Метро')
     let response=grid()
     const t=Date.now()
     await slider.fill('5')
     const first=(await (await response).json()).features
     assert(first.length>0)
     await page.waitForFunction(()=>!document.querySelector('.map-status')?.textContent?.includes('Обновляем'))
     await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true)))))
     console.log('Update ms',Date.now()-t,'cells',first.length)
     await page.locator('.criterion summary').first().click()
     await page.getByLabel('Обязательное условие').check()
     response=grid()
     await page.getByLabel('Максимум',{exact:true}).fill('1')
     assert((await (await response).json()).features.some(f=>f.properties.status==='rejected'))
     await shot(page,'constraints-'+width)
     await page.getByLabel('Шаблон предпочтений').selectOption('1')
     await button('Лучшие места').click()
     await panel().locator('.place').first().waitFor()
     await shot(page,'recommendations-'+width)
     await button('Добавить в избранное').first().click()
     await button('На карте').first().click()
     await page.locator('article.detail h2').waitFor()
     await page.waitForTimeout(700)
     await shot(page,'detail-'+width)
     await button('Закрыть карточку').click()
     await button('Слои карты').click()
     await page.locator('.layer-box input[type=range]').fill('55')
     await page.reload({waitUntil:'networkidle'})
     await button('Избранное').click()
     assert.equal(await panel().locator('.place').count(),1)
     await button('Назад').click()
     assert.equal(await page.getByLabel('Шаблон предпочтений').inputValue(),'1')
     await button('Свернуть панель').click()
     await button('Слои карты').click()
     assert.equal(await page.locator('.layer-box input[type=range]').inputValue(),'55')
     await button('Слои карты').click()
     await page.locator('.area-btn').click()
     await button('Мурино').click()
     await page.waitForTimeout(1100)
     await page.locator('.area-btn').click()
     await button('Нарисовать область').click()
     const box=await page.locator('.map').boundingBox()
     const path=[[.23,.33],[.7,.32],[.7,.65],[.23,.65],[.23,.33]]
     const filtered=page.waitForResponse(r=>r.url().includes('scoring/top')&&r.request().postDataJSON().polygon)
     for(const [x,y] of path)await page.mouse.click(box.x+box.width*x,box.y+box.height*y,{delay:50})
     const result=await (await filtered).json()
     assert(result.total>0&&result.total<5482)
     await shot(page,'polygon-'+width)
     await page.locator('.area-btn').click()
     await button('Сбросить область').click()
     await button('Настройки').click()
     page.once('dialog',d=>d.accept())
     await button('Сбросить настройки и избранное').click()
     await button('Избранное').click()
     assert.equal(await panel().locator('.place').count(),0)
   }
   if(width===1280){
     await page.route('**/api/scoring/grid?**',route=>route.abort(),{times:1})
     await page.getByLabel('Важность · Метро').fill('2')
     await page.locator('.map-status button').click()
     await settle(page)
     assert.equal(await page.locator('.map-status').innerText(),'')
     await page.locator('.metric>button').click()
     const refreshed=grid()
     await button('Растительность · %').click()
     const raw=await (await refreshed).json()
     assert(raw.features.every(f=>'value' in f.properties))
     await button('Очистить').click()
     await button('Лучшие места').click()
     await page.getByText('Включите хотя бы один критерий.').waitFor()
     await button('Назад').click()
     await page.context().setOffline(true)
     await page.getByText('Нет соединения',{exact:false}).first().waitFor()
     await page.context().setOffline(false)
     await page.setViewportSize({width:390,height:844})
     await settle(page)
     assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
   }
   if(width===1920){
     const layer=page.locator('.map')
     const box=await layer.boundingBox()
     const response=await firstGrid
     const [a,b,c,d]=new URL(response.url()).searchParams.get('bbox').split(',').map(Number)
     const cells=(await response.json()).features
     const points=cells.filter(f=>f.geometry.type==='Polygon').map(f=>{
       const ring=f.geometry.coordinates[0].slice(0,-1)
       const x=ring.reduce((n,[x])=>n+x,0)/ring.length
       const y=ring.reduce((n,[,y])=>n+y,0)/ring.length
       return [(6378137*x*Math.PI/180-a)/(c-a),(d-6378137*Math.asinh(Math.tan(y*Math.PI/180)))/(d-b),f.properties.h3]
     })
     const [px,py,id]=points.find(([x,y])=>x>.25&&x<.55&&y>.25&&y<.6)
     await page.mouse.click(box.x+box.width*px,box.y+box.height*py)
     await page.locator('article.detail').waitFor()
     assert((await page.locator('article.detail').textContent()).includes(id))
     await button('Закрыть карточку').click()
     await page.locator('.area-btn').click()
     await button('Центральный район').click()
     await settle(page)
     assert.equal(await page.locator('.area-btn').innerText(),'Центральный район')
   }
   await page.close()
 }
 assert.deepEqual(errors,[])
}finally{await browser.close()}
