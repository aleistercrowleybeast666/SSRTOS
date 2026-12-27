// Local files, real JS. No service, analytics, plugin or external requests.
'use strict';
const {chromium} = require('playwright-core');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL, fileURLToPath} = require('node:url');

async function exercise(browser, root, output) {
  const errors = new Set();
  const data = JSON.parse(fs.readFileSync(path.join(root,'data/snapshot.json'),'utf8'));
  let documents = 0;
  for (const width of [1360,390,768,320]) {
    const context = await browser.newContext({viewport:{width, height:width>800 ? 860:830}, colorScheme:'light',
      offline:true, reducedMotion:'reduce'});
    const tab = await context.newPage();
    tab.setDefaultTimeout(8000);
    tab.on('pageerror', error => errors.add('page ' + error.message));
    tab.on('requestfailed', r => errors.add('failed request ' + new URL(r.url()).pathname.split('/').pop()));
    tab.on('request', r => { if (new URL(r.url()).protocol !== 'file:') errors.add('external dependency'); });
    for (const locale of ['zh','en']) {
      const file = p => pathToFileURL(path.join(root, locale === 'en' ? 'en' : '',p,'index.html')).href;
      for (const name of ['', 'quickstart','docs','performance','verification','downloads']) {
        const key = name || 'home';
        await tab.goto(file(name));
        await tab.waitForLoadState('load');
        assert.equal(await tab.locator('html').getAttribute('lang'), locale === 'en' ? 'en' : 'zh-CN');
        const other = await tab.locator('[data-language]').getAttribute('href');
        assert.ok(fs.existsSync(fileURLToPath(new URL(other, tab.url()))));
        assert.equal(new URL(other, tab.url()).href.includes('/en/'), locale !== 'en');
        const targets = await tab.locator('a[href]').evaluateAll(links=>links.map(a=>a.href));
        for (const target of targets) {
          if (target.startsWith('file:')) assert.ok(fs.existsSync(fileURLToPath(target)), 'broken link ' + target);
        }
        for (const color of ['light','dark']) {
          if (await tab.getAttribute('html','data-theme') !== color) await tab.click('#theme');
          assert.equal(await tab.getAttribute('html','data-theme'), color);
          const layout = await tab.evaluate(() => ({
            right:document.documentElement.scrollWidth,
            missing:Array.from(document.images).filter(img=>!img.naturalWidth).length,
            main:document.querySelector('h1').textContent.trim().length,
            clipped:Array.from(document.querySelectorAll('h1,h2,h3,.button,summary,.state,.release'))
              .filter(el=>el.clientWidth&&el.scrollWidth>el.clientWidth+2).map(el=>el.textContent.trim().slice(0,24))
          }));
          if (layout.right>width || layout.missing || !layout.main || layout.clipped.length) {
            errors.add([locale,key,width,color,JSON.stringify(layout)].join(' '));
          }
          if (output && ((width===1360 && locale==='zh' && color==='light') ||
            (width===390 && locale==='en' && color==='dark') ||
            (key==='home' && [390,1360].includes(width)))) {
            const filename = path.join(output, [locale,key,width,color].join('-')+'.png');
            await tab.screenshot({path:filename});
          }
          ++documents;
        }
        if (key === 'home') {
          await tab.click('[data-profile=g474rc]');
          assert.equal(await tab.textContent('#part'),'STM32G474RET6');
          await tab.click('[data-profile=h743zi]');
          assert.equal(await tab.textContent('#frequency'),'160');
          assert.ok(await tab.isVisible('#frequency'));
          assert.equal(await tab.textContent('#part'),'STM32H743ZIT6');
          assert.ok((await tab.getAttribute('.pitch .outline','href')).endsWith('board=h743zi&metric=switch'));
          if (width < 870) {
            await tab.click('#menubtn');
            assert.ok(await tab.isVisible('nav'));
            await tab.keyboard.press('Escape');
            assert.ok(!await tab.isVisible('nav'));
          }
        }
        if (key === 'performance') {
          assert.equal(await tab.locator('#measure tbody tr:visible').count(),56);
          await tab.selectOption('#board','g474rc');
          const part = await tab.textContent('.profilegrid article:visible');
          assert.ok(part.includes('STM32G474RET6') && part.includes('STM32G474RCT6'));
          await tab.selectOption('#board','h743zi-i');
          await tab.selectOption('#metric','switch');
          await tab.click('[data-unit=cycles]');
          const row = tab.locator('#measure tbody tr:visible');
          assert.equal(await row.count(),1);
          const expected = data.profiles.find(c=>c.id==='h743zi-i').values.switch.cycles.maximum;
          assert.equal(+(await row.locator('td').last().textContent()).replace(/,/g,''),expected);
          assert.equal(await tab.locator('#bars>div').count(),1);
          await tab.click('[data-unit=us]');
          await tab.selectOption('#board','all');
          assert.equal(await tab.locator('#bars>div').count(),4);
          await tab.click('[data-language]');
          assert.equal(await tab.inputValue('#metric'),'switch');
        }
        if (key === 'verification') {
          const n = () => tab.locator('.matrix details:visible').count();
          assert.equal(await n(), data.criteria.length);
          await tab.selectOption('#group','R');
          assert.equal(await n(),4);
          await tab.click('#clear');
          for (const id of ['F407', 'G474', 'H743']) {
            await tab.selectOption('#mcu', id);
            const want = data.criteria.filter(r=>r.boards.includes(id));
            assert(want.length > 1 && want.length < data.criteria.length);
            assert.equal(await n(),want.length);
            assert.equal(await tab.isVisible('#B49'),id==='H743');
            assert.ok(await tab.isVisible('#B13h'));
          }
          await tab.click('#clear');
          await tab.selectOption('#grade','UNKNOWN');
          assert.equal(await n(),data.criteria.filter(r=>r.status==='UNKNOWN').length);
          await tab.click('#clear');
          await tab.fill('#search','B13h');
          assert.equal(await n(),1);
          await tab.click('#B13h summary');
          assert.ok(await tab.isVisible('#B13h .sources'));
          await tab.fill('#search','none-000');
          assert.equal(await n(),0);
          await tab.click('#clear');
          await tab.selectOption('#mode','Protected');
          assert.equal(await n(),data.modes.Protected.total);
          await tab.click('a[href="#bench"]');
          assert.equal(await tab.locator('#bench article').count(),9);
          const trial = data.bench.followup;
          for (const value of [trial.card.ticks, trial.can["F4-B"].sent, trial.relay["F4-B"].auxiliary,
              trial.adc.reference.wrong + trial.adc.copy.wrong]) {
            assert.ok((await tab.textContent('#bench')).includes(value.toLocaleString('en-US')));
          }
          assert.ok((await tab.textContent('#bench')).includes(data.bench.can.rounds.toLocaleString('en-US')));
          await tab.locator('#bench a[href="#A28"]').first().click();
          await tab.waitForSelector('#A28 .sources',{state:'visible'});
          assert.ok(await tab.isVisible('#A28 .sources'));
          await tab.click('a[href="#duration"]');
          const sites = data.overnight ? data.overnight.sites : [];
          assert.equal(sites.length, data.draft && data.overnight === null ? 0 : 4);
          const records = tab.locator('#duration tbody tr');
          assert.equal(await records.count(),sites.length);
          for (const [i,site] of sites.entries()) {
            const cells = await records.nth(i).locator('th,td').allTextContents();
            assert.deepEqual(cells.slice(0,2),[site.name,site.status]);
            assert.equal(cells[3],site.usable+'/'+site.groups);
            assert.equal(cells[4],site.loops.toLocaleString('en-US'));
            assert.equal(cells[5],site.restarts.toLocaleString('en-US'));
            assert.equal(cells[6],String(site.missed));
          }
          await tab.locator('#duration a[href="#C06"]').click();
          await tab.waitForSelector('#C06 .sources',{state:'visible'});
          await tab.goto(file(name)+'#C09');
          assert.ok(await tab.isVisible('#C09 .sources'));
        }
      }
      if (data.draft) {
        await tab.goto(file('verification'));
        const ref = tab.locator('#platforms a[data-selector]');
        for (const {board} of data.platforms.rows) {
          const link = tab.locator('#platforms [data-board="' + board + '"]');
          assert.ok((await tab.innerText('#platforms')).includes(board));
          await link.click();
          assert.ok(await tab.isVisible('[data-mcu="' + board + '"][aria-expanded="true"]'));
          assert.ok(await tab.isVisible('.runs'));
          await tab.goto(file('verification'));
        }
        await ref.click();
        await tab.waitForSelector('#choices button');
        assert.equal(await tab.getAttribute('html', 'lang'), locale === 'en' ? 'en' : 'zh-Hans');
        await tab.locator('#choices button').last().click();
        await tab.selectOption('#reuse', 'board');
        const parts = await tab.locator('.entry').evaluateAll(rows => rows.map(x => x.dataset.mcu));
        assert.deepEqual(parts, data.platforms.rows.map(r => r.board));
        for (const board of parts) {
          await tab.click('[data-mcu="' + board + '"]');
          assert.ok(await tab.isVisible('.runs'));
          const links = await tab.locator('a[href]').evaluateAll(all => all.map(a => a.href));
          for (const url of links) assert.ok(fs.existsSync(fileURLToPath(url)), 'missing receipt ' + url);
        }
      }
    }
    await context.close();
    console.log('CHECK',width,'12 pages, light and dark');
  }
  for (const e of errors) console.error(e);
  assert.equal(errors.size,0);
  console.log('PASS',documents,'layouts, bilingual links, mobile navigation, profiles, units, scopes and search');
}

async function main() {
  const [root, output] = process.argv.slice(2);
  if (!root) throw new Error('usage: node website/check.cjs generated-site [new-screenshot-dir]');
  if (output) fs.mkdirSync(output);
  const browser=await chromium.launch({channel:process.env.SS_BROWSER||'msedge',headless:true,
    args:['--disable-background-networking','--no-first-run']});
  try {await exercise(browser,path.resolve(root),output);} finally {await browser.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
