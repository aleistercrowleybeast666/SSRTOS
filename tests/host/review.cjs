/* Exercise the offline report with the network disabled. */
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const {pathToFileURL,fileURLToPath} = require('node:url')
const {chromium} = require('playwright-core')
const root=path.resolve(__dirname,'../..')
const out=path.join(root,'target','acceptance','review')
const readJson = file => JSON.parse(fs.readFileSync(path.join(root,file),'utf8'))
const costs=readJson('tests/performance/results/size.json')

async function check(){
  fs.mkdirSync(out,{recursive:true})
  const browser=await chromium.launch({channel:'msedge',headless:true,
    args:['--disable-background-networking','--no-first-run']})
  try{
    const page=await browser.newPage({viewport:{width:1430,height:900},colorScheme:'light',offline:true})
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    page.on('console',event=>{if(event.type()==='error')errors.push(event.text())})
    page.on('request',r=>{if(!r.url().startsWith('file:'))errors.push(r.url())})
    page.setDefaultTimeout(6000)
    await page.goto(pathToFileURL(path.join(root,'docs/REVIEW.html')).href)
    const text=key=>page.locator('#'+key).innerText()
    const shot=key=>page.screenshot({path:path.join(out,key+'.png')})
    await page.locator('#plot polyline').first().waitFor()
    await shot('overview')
    for(const [key,row] of Object.entries(costs)){
      await page.selectOption('#profile',key)
      assert.equal(await text('flash'),row.flash.toLocaleString('en-US'))
      assert.equal(await text('ram'),row.ram.toLocaleString('en-US'))
      assert.equal(await text('bin'),row.bin.toLocaleString('en-US')+' B')
    }
    await page.selectOption('#profile','Minimal407')
    await page.locator('a[href="#timing"]').click()
    await shot('timing')
    for(const b of ['f407ve','g474rc']){
      await page.locator('#timing [data-board='+b+']').click()
      const row=readJson('tests/hardware/results/'+b+'-control_loop-cycles.json').observation
      const later=readJson('tests/hardware/results/'+b+'-control_loop-progress.json').observation
      assert.equal(row.raw_sha256,later.raw_sha256)
      const delta=later.controller.rounds-row.controller.rounds
      const seconds=(Date.parse(later.observed_utc)-Date.parse(row.observed_utc))/1000
      const summary=await text('progress')
      assert(summary.includes(delta.toLocaleString('en-US')+' 轮'))
      assert(summary.includes(seconds.toLocaleString('en-US')+' 秒'))
      const rate=Number(summary.match(/平均约 ([\d,.]+) 轮/)[1].replaceAll(',',''))
      assert(Math.abs(rate-delta/seconds)<=0.05)
      assert((await page.locator('#progress-link').getAttribute('href')).endsWith(b+'-control_loop-progress.json'))
      const frames=row.grouped.map(g=>g.elapsed_cycles.maximum).concat([row.sample_to_completion.maximum])
      for(let index=0;index<3;index++){
        await page.selectOption('#metric',String(index))
        const shown=await text('maximum')
        assert(Math.abs(Number(shown)-frames[index]/16)<0.00051)
        if (b==='g474rc' && index===2) assert.equal(shown,'808.062')
        assert.equal(await page.locator('#plot polyline').count(),2)
        for(let round=1;round<=32;round++){
          await page.locator('#round').fill(String(round))
          const pair=await text('pair')
          const raw=Buffer.from(row.rows_hex[(round-1)*2+(index===1?1:0)],'hex')
          const last=index===2?Buffer.from(row.rows_hex[round*2-1],'hex'):raw
          const count=(last.readUInt32LE(20)-raw.readUInt32LE(12))>>>0
          assert(pair.endsWith('→ '+count.toLocaleString('en-US')+' 周期'))
        }
      }
      assert.equal(await page.locator('#results article').count(),6)
      assert((await text('results')).includes((b==='f407ve'?'10,240':'11,520')+' B'))
      for(const a of await page.locator('a').all()){
        const url=new URL(await a.getAttribute('href'),page.url())
        assert.equal(url.protocol,'file:')
        const file=fileURLToPath(url)
        assert(file.startsWith(root+path.sep) && fs.statSync(file).isFile(),file)
      }
    }
    await page.locator('#theme').click()
    assert(await page.locator('html.dark').count())
    await page.locator('a[href="#services"]').click()
    await shot('services-dark')
    await page.locator('#services [data-board=f407ve]').click()
    assert.equal(await page.locator('#timing [data-board=f407ve]').getAttribute('aria-pressed'),'true')
    await page.locator('#timing details summary').click()
    await page.locator('#recheck summary').click()
    const commands=await page.locator('#recheck code').allTextContents()
    assert.deepEqual(commands,['python scripts/check-review.py --records-only','. .\\scripts\\env.ps1',
      'python scripts/check-review.py','python scripts/build-boards.py'])
    for(const cmd of commands.filter(s=>s.startsWith('python '))){
      assert(fs.statSync(path.resolve(root,cmd.split(' ')[1])).isFile())
    }
    await page.locator('#recheck').scrollIntoViewIfNeeded()
    await shot('recheck')
    for(const width of [960,768,640,390,320]){
      await page.setViewportSize({width,height:840})
      await page.locator('a[href="#timing"]').click()
      await page.selectOption('#metric','2')
      const excess=await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth)
      assert(excess<=1,'horizontal overflow '+width+' +'+excess)
      if(width===390)await shot('mobile')
      if(width===320){
        await page.locator('#recheck').scrollIntoViewIfNeeded()
        await shot('recheck-mobile')
      }
    }
    assert.deepEqual(errors,[])
    console.log('PASS offline review, 39 profiles, 2 boards, 3 timing intervals, raw counts, links, narrow and dark layouts')
  }finally{await browser.close()}
}
check().catch(e=>{console.error(e);process.exitCode=1})
