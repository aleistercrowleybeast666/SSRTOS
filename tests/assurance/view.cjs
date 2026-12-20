/* Test the generated file in an offline browser, without a local server. */
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const {pathToFileURL, fileURLToPath} = require('node:url')
const {chromium} = require('playwright-core')
const root = path.resolve(__dirname, '../..')
const out = path.join(root, 'target/assurance/review')
const source = fs.readFileSync(path.join(root,'docs/ASSURANCE_GAP.md'),'utf8')
const ids = [...source.matchAll(/^\| ([A-Z]\d\d) \|/gm)].map(m=>m[1])
const report = pathToFileURL(path.join(root,'docs/ASSURANCE_GAP.html')).href

async function verifyLinks(page){
  const links = await page.locator('a[href]').evaluateAll(els=>els.map(el=>el.href))
  for (const link of new Set(links)){
    const url = new URL(link)
    if (url.protocol === 'https:') continue
    assert.equal(url.protocol,'file:',link)
    const name = fileURLToPath(url)
    const local = path.relative(root,name)
    assert(!local.startsWith('..') && !path.isAbsolute(local) && fs.existsSync(name),link)
    if (name === fileURLToPath(report) && url.hash){
      assert.equal(await page.locator(url.hash).count(),1,url.hash)
    }
  }
  return links.length
}

async function check(){
  fs.mkdirSync(out, {recursive:true})
  const browser = await chromium.launch({channel:'msedge',headless:true,
    args:['--disable-background-networking','--no-first-run']})
  try{
    const page = await browser.newPage({viewport:{width:1390,height:890},colorScheme:'light',offline:true})
    const errors = []
    page.on('pageerror',e=>errors.push(e.message))
    page.on('console',m=>{if(m.type()==='error') errors.push(m.text())})
    page.on('request',r=>{if(!r.url().startsWith('file:')) errors.push(r.url())})
    page.setDefaultTimeout(5000)
    await page.goto(report)
    const rows = page.locator('article:visible')
    const shot = name=>page.screenshot({path:path.join(out,name+'.png')})
    const assertFits = async width=>{
      await page.setViewportSize({width,height:890})
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width, 'layout at '+width)
    }
    assert.equal(ids.length,49)
    assert.deepEqual(await rows.evaluateAll(els=>els.map(el=>el.id)),ids)
    const links = await verifyLinks(page)
    await page.click('#bench summary')
    assert.equal(await page.locator('#bench li:visible').count(),4)
    await shot('desktop')
    for (const [kind,n] of Object.entries({yes:10,some:29,open:8,na:2,all:49})){
      await page.click('[data-kind="'+kind+'"]')
      assert.equal(await rows.count(),n,kind)
    }
    for (const topic of new Set(ids.map(i=>i[0]))){
      await page.click('[data-area="'+topic+'"]')
      assert.equal(await rows.count(),ids.filter(i=>i[0]===topic).length,topic)
    }
    await page.click('[data-area="T"]')
    await page.fill('#q','t08  CPU')
    assert.equal(await rows.count(),1)
    assert.equal(await rows.first().getAttribute('id'),'T08')
    await page.fill('#q','unknown-xyz-000')
    assert(await page.isVisible('#empty'))
    await page.click('#clear')
    assert.equal(await rows.count(),ids.length)
    await page.fill('#q','H06')
    assert(await rows.count()>0 && await rows.count()<ids.length)
    await page.click('[data-kind="na"]')
    await page.goto(report+'#P01')
    await page.waitForSelector('#P01:visible')
    assert.equal(await rows.count(),ids.length)
    await page.click('#theme')
    assert(await page.locator('html.dark').count())
    for (const width of [1320,1150,960,901,850,680,480,390,320,360]) await assertFits(width)
    await page.click('#bench summary')
    await page.selectOption('#topic','T')
    assert.equal(await rows.count(),8)
    await page.evaluate(()=>window.scrollTo(0,0))
    await shot('mobile')
    await page.click('#clear')
    assert.equal(await rows.count(),ids.length)
    assert.deepEqual(errors,[])
    console.log('PASS offline assurance report, 49 rows, '+links+' links, filters, hash, light/dark and 10 viewport sizes')
  } finally {
    await browser.close()
  }
}
check().catch(e=>{console.error(e);process.exitCode=1})
