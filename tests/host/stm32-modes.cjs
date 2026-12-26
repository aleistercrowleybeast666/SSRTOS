/* Local static artifact only. Fresh browser context with networking disabled. */
'use strict'
const assert = require('node:assert/strict')
const { chromium } = require('playwright-core')
const { pathToFileURL } = require('node:url')
const path = require('node:path')
const pageFile = path.resolve(process.argv[2] || path.join(__dirname, '../../docs/STM32_MODES.html'))

async function exercise(browser,width) {
  const page = await browser.newPage({ viewport:{width,height:810}, colorScheme:'light', offline:true })
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.on('request', req => { if (!req.url().startsWith('file:')) errors.push('unexpected request') })
  page.setDefaultTimeout(5000)
  await page.goto(pathToFileURL(pageFile).href)
  const $ = s => page.locator(s)
  const noOverflow = async () => assert(await page.evaluate(() =>
    document.documentElement.scrollWidth === innerWidth && [...document.querySelectorAll('.entry,.detail')]
      .every(r => r.clientWidth >= r.scrollWidth)), 'layout overflow '+width)
  const open = async name => {
    await $('#q').fill(name)
    assert.equal(await $('.entry').count(),1)
    await $('.entry').click()
    await noOverflow()
    return await $('.detail').innerText()
  }
  assert.equal(await $('.filters button').count(),4)
  assert.equal(await $('.entry').count(),30)
  await noOverflow()
  await $('#next').click()
  assert.match(await $('#page').innerText(),/^2 \/ /)
  await $('#prev').click()
  await $('#family').selectOption('G4')
  await $('#choices button').nth(3).click()
  assert.equal(await $('.entry').count(),1)
  assert.match(await open('g474ret6'), /STM32G474RCT6/)
  assert.match(await $('.detail').innerText(), /g474rc-quota/)
  await $('#lang').click()
  await $('#theme').click()
  assert.equal(await page.locator('html').getAttribute('lang'),'en')
  assert.equal(await page.locator('html').getAttribute('class'),'dark')
  assert.match(await $('.detail').innerText(), /RC-sized/)
  await noOverflow()
  if (process.env.SSRTOS_VIEW_CAPTURE) await page.screenshot({path:path.join(process.env.SSRTOS_VIEW_CAPTURE,'mode-view-'+width+'.png')})
  await $('#clear').click()
  await $('#q').fill('G474')
  assert.equal(await $('.entry').count(),25)
  const rc = await open('STM32G474RCT6')
  assert.doesNotMatch(rc,/g474rc-quota/)
  assert.match(rc,/UNKNOWN/)
  if (Object.keys(await page.evaluate(() => JSON.parse(document.querySelector('#data').textContent).builds)).length) {
    assert.match(rc,/Built for this entry/)
    assert.match(await open('STM32G474CCT6'),/Group representative only/)
  }
  assert.match(await open('F103C8T6'),/32-bit compare/)
  assert.match(await open('L476RGT6'),/ss assess --mcu STM32L476RGT6 --json/)
  assert.match(await open('G071C6T6'),/32 KiB/)
  assert.match(await open('H747XIH6'),/BCM4=0/)
  assert.match(await open('WL55JCI6'),/C2BOOTS=0/)
  assert.match(await open('L010F4P6'),/4 KiB/)
  await $('#q').fill('L476RGT6Q')
  assert.equal(await $('.entry').count(),0)
  await $('#clear').click()
  await $('#lang').click()
  await $('#theme').click()
  await $('#choices button').nth(2).click()
  await noOverflow()
  assert.equal(await page.locator('html').getAttribute('class'),'light')
  if (process.env.SSRTOS_VIEW_CAPTURE) await page.screenshot({path:path.join(process.env.SSRTOS_VIEW_CAPTURE,'mode-list-'+width+'.png')})
  assert.deepEqual(errors,[])
  await page.close()
  console.log('PASS',width,'offline class, part, family, historical evidence, conditions and themes')
}

;(async () => {
  const browser = await chromium.launch({channel:'msedge',headless:true,args:['--disable-background-networking','--no-first-run']})
  try {
    for (const width of [1360,768,375,320]) await exercise(browser,width)
  } finally { await browser.close() }
})().catch(e=>{ console.error(e);process.exitCode=1 })
