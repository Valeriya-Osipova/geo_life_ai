import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
const browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL||'msedge'})
try{
 for(const width of [1440,390]){
  // Two six-turn runs exceed the backend's ten turns per minute.
  if(width===390)await new Promise(resolve=>setTimeout(resolve,61000))
  const page=await browser.newPage({viewport:{width,height:width===390?844:900},hasTouch:width===390,
    extraHTTPHeaders:{'X-LifeMap-Local-Only':'1'}})
  page.setDefaultTimeout(9000)
  const button=name=>page.getByRole('button',{name,exact:true})
  const saved=()=>page.evaluate(()=>JSON.parse(localStorage['lifemap.v2']).profile)
  const settings=()=>page.evaluate(()=>JSON.parse(localStorage['lifemap.v2']))
  const shot=async label=>{
    await page.waitForTimeout(700)
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await page.screenshot({path:'../docs/screenshots/'+label+'-'+width+'.png'})
  }
  await page.goto('http://127.0.0.1:8015/')
  await page.waitForFunction(()=>localStorage['lifemap.v2'])
  const initial=await settings()
  initial.opacity=48
  initial.saved=[{h3:'8911060607bffff',origin:[30.31,59.95],areas:['Санкт-Петербург'],nearby:null}]
  initial.profile.rules[0].maximum=1
  await page.evaluate(s=>localStorage.setItem('lifemap.v2',JSON.stringify(s)),initial)
  await page.reload({waitUntil:'networkidle'})
  if(width===390)await button('Предпочтения').click()
  await button('AI-ассистент').click()
  const input=page.locator('.chat textarea')
  await input.fill('пример')
  await input.press('Shift+Enter')
  assert.equal(await input.inputValue(),'пример\n')
  const box=await button('Отправить').boundingBox()
  assert(box.width===44&&box.height===44)
  const messages=['Хочу жить в Мурино рядом с парком и футбольным полем','Добавь торговые центры',
    'До метро не больше 15 минут','Теперь ищи только в Приморском районе',
    'Сделай торговые центры менее важными','Верни поиск по всему Петербургу']
  for(const [i,msg] of messages.entries()){
    await input.fill(msg)
    const chat=page.waitForResponse(r=>r.url().endsWith('/ai/chat'))
    const grid=page.waitForResponse(r=>r.url().includes('scoring/grid')&&r.ok())
    const top=page.waitForResponse(r=>r.url().includes('scoring/top')&&r.ok())
    await input.press('Enter')
    const response=await chat
    assert.equal(response.status(),200)
    const data=await response.json()
    assert(data.applied&&data.answer.guidance&&data.usage.usd===0)
    assert.equal(data.profile_intent,i===0?'replace_profile':'update_profile')
    if(i===0)assert.deepEqual(data.profile.rules.map(r=>r.feature).sort(),['football_min','park_min'])
    await page.getByText(data.answer.guidance,{exact:true}).last().waitFor()
    const result=await top
    assert.equal((await result.json()).ranked,data.summary.ranked)
    assert.deepEqual(result.request().postDataJSON(),data.profile)
    const frame=await grid
    assert.deepEqual(frame.request().postDataJSON(),data.profile)
    assert.deepEqual(await saved(),data.profile)
    assert.deepEqual((await settings()).saved,initial.saved)
    assert.equal((await settings()).opacity,48)
    assert.equal(data.profile.district,i===3||i===4?1115367:null)
    assert.deepEqual(data.profile.areas,[i<3?'murino':'spb'])
    assert(!(await page.locator('.chat').innerText()).includes('$'))
    if(i===1)await shot('chat')
    await page.waitForTimeout(480)
  }
  await button('Отменить изменение').click()
  await page.waitForFunction(()=>JSON.parse(localStorage['lifemap.v2']).profile.district===1115367)
  assert.equal((await saved()).rules.find(r=>r.feature==='mall_min').weight,2)
  await button('Вручную').click()
  assert.equal(await page.getByLabel('Максимум',{exact:true}).count(),1)
  assert.equal(await page.getByLabel('Максимум',{exact:true}).inputValue(),'15')
  await page.locator('.group-head').filter({hasText:'Транспорт'}).click()
  await page.locator('.group-head').filter({hasText:'Повседневная'}).click()
  await page.getByLabel('Важность · Торговый центр').scrollIntoViewIfNeeded()
  assert.equal(await page.getByLabel('Важность · Торговый центр').inputValue(),'2')
  await shot('mall')
  await button('Свернуть панель').click()
  await page.locator('.metric>button').click()
  const layer=page.waitForResponse(r=>r.url().includes('metric=mall_min')&&r.ok())
  await button('Торговый центр · мин').click()
  assert((await (await layer).json()).features.some(f=>f.properties.value!=null))
  await page.close()
  console.log('Six commands, grid, ranking, undo and mall layer OK',width)
 }
}finally{await browser.close()}
