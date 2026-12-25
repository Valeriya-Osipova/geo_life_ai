import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
import {mkdir} from 'node:fs/promises'

const browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL || 'msedge',headless:true})
try {
 const page=await browser.newPage({viewport:{width:1250,height:810}})
 const errors=[]
 page.on('pageerror',err=>errors.push(String(err)))
 page.on('response',r=>{if(r.status()>=400)errors.push(r.url())})
 const api=()=>page.waitForResponse(r=>r.url().includes('/api/features')&&r.ok())
 const initial=api()
 await page.goto('http://127.0.0.1:8014/')
 const data=await (await initial).json()
 assert(data.counts.residential>0 && data.counts.road>0)
 await page.locator('#map canvas').first().waitFor()
 await page.waitForFunction(()=>document.querySelector('footer')?.innerText.includes('объект'))
 const bounds=await page.locator('#map').boundingBox()
 const [x,y,X,Y]=(await initial).url().split('bbox=')[1].split('&')[0].split(',').map(Number)
 assert.equal(data.truncated.length,0)
 await mkdir('../data',{recursive:true})
 await page.screenshot({path:'../data/start.png'})
 const point=data.features.find(f=>f.geometry.type==='Point')
 const [lon,lat]=point.geometry.coordinates
 await page.mouse.click(bounds.x+bounds.width*(6378137*lon*Math.PI/180-x)/(X-x),
   bounds.y+bounds.height*(Y-6378137*Math.asinh(Math.tan(lat*Math.PI/180)))/(Y-y))
 await page.locator('.info').waitFor({timeout:5000})
 await page.locator('.info button').click()
 const next=api()
 await page.getByText('Жилые здания',{exact:false}).first().click()
 const hidden=await (await next).json()
 assert(!('residential' in hidden.counts))
 await page.waitForLoadState('networkidle')
 const raster=page.waitForResponse(r=>r.url().includes('/api/cover')&&r.ok())
 await page.getByText('WorldCover · 2021',{exact:false}).first().click()
 assert((await (await raster).body()).length>1000)
 await page.waitForLoadState('networkidle')
 await page.screenshot({path:'../data/map.png'})
 await page.getByRole('button',{name:'Мурино'}).click()
 await page.waitForTimeout(500)
 await page.waitForLoadState('networkidle')
 await page.getByRole('button',{name:'Обзор'}).click()
 await page.waitForTimeout(500)
 await page.waitForLoadState('networkidle')
 assert.equal(errors.length,0,errors.join(','))
 console.log('Edge: map, point attributes, toggle, raster, navigation OK',data.counts)
} finally { await browser.close() }
