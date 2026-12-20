/* Run against the local report or an installed SDK. No web assets or devices. */
'use strict';
const assert = require('node:assert/strict');
const {existsSync, mkdirSync, readFileSync} = require('node:fs');
const {resolve, relative, isAbsolute, join} = require('node:path');
const {pathToFileURL, fileURLToPath} = require('node:url');
const {chromium} = require('playwright-core');

const root = resolve(__dirname, '../..');
const folder = join(root, 'docs', 'acceptance');
const report = pathToFileURL(join(folder, 'index.html')).href;
const previews = process.argv.includes('--preview');
const previewDir = join(root, 'target', 'acceptance');
const errors = [];
const targets = new Set();
const required = [42, 1, 3, 3, 34, 1, 6, 4];
const kinds = ['PASS', 'FAIL', 'UNKNOWN', 'N/A'];

async function snapshot(page, name, height) {
  if (!previews) return;
  mkdirSync(previewDir, {recursive:true});
  await page.screenshot({animations:'disabled', path: join(previewDir, 'report-' + name + '.png'),
    clip: {x: 0, y: 0, width: page.viewportSize().width, height}});
}
async function verifyFit(page) {
  const overflow = await page.evaluate(() => {
    const narrow = [...document.querySelectorAll('body, .wrap, .card, .bar, .metric, .panel, .row, .grid, .details, .check, .chip, .pill, .line, .line>div, .links, nav, main, footer')];
    return narrow.filter(e => e.clientWidth && e.scrollWidth > e.clientWidth + 1)
      .slice(0, 4).map(e => [e.className, e.clientWidth, e.scrollWidth, e.innerText.slice(0, 30)]);
  });
  assert.deepEqual(overflow, [], JSON.stringify({width:page.viewportSize().width, overflow}));
}
async function readLinks(page) {
  for (const target of await page.locator('a').evaluateAll(args => args.map(a => a.href))) {
    if (targets.has(target)) continue;
    const url = new URL(target);
    assert.equal(url.protocol, 'file:');
    const path = fileURLToPath(url);
    assert.ok(!isAbsolute(relative(root, path)) && !relative(root, path).startsWith('..'), target);
    assert.ok(existsSync(path), target);
    if (url.hash) assert.ok(readFileSync(path, 'utf8').includes('id="' + url.hash.slice(1) + '"'), target);
    targets.add(target);
  }
}
async function filter(page, value) {
  await page.locator('#pills button[data-value="' + value + '"]').click();
}
async function see(page, query, expected) {
  await page.locator('#search').fill(query);
  assert.equal(await page.locator('.row').count(), expected, query);
}
async function main() {
  const browser = await chromium.launch({channel: 'msedge', headless:true, args:['--disable-gpu']});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:960}, colorScheme:'light', offline:true});
    page.setDefaultTimeout(5000);
    page.on('pageerror', e => errors.push(String(e)));
    page.on('request', req => { if (!req.url().startsWith('file:')) errors.push(req.url()); });
    await page.goto(report);
    assert.equal(await page.locator('.row').count(), 49);
    await snapshot(page, 'preview', 900);
    for (let i = 0; i < 2; i++) {
      await page.locator('#card-' + i).click();
      await readLinks(page);
      for (let k = 0; k < kinds.length; k++) {
        const kind = kinds[k];
        await filter(page, kind);
        const keys = await page.locator('.row').evaluateAll(items => items.map(n => n.dataset.key));
        assert.equal(keys.length, required[i * 4 + k]);
        assert.equal(await page.locator('.row[data-status="' + kind + '"]').count(), keys.length);
        if (k === 1) assert.deepEqual(keys, [i ? 'P43':'F44']);
      }
    }
    await filter(page, '');
    await see(page, 'P16', 1);
    await page.locator('summary').first().press('Enter');
    await page.locator('.details button', {hasText:'quota'}).click();
    assert.equal(await page.locator('.row').count(), 3);
    await page.locator('#card-1').click();
    await see(page, 'P11', 1);
    await page.locator('summary').first().click();
    await page.locator('.details button', {hasText:'dma'}).click();
    assert.equal(await page.locator('.row').count(), 1);
    assert.equal(await page.locator('.row .mono').first().innerText(), 'H743');
    await see(page, 'no-such-case', 0);
    await page.locator('#reset').click();
    assert.equal(await page.locator('.row').count(), 104);
    await readLinks(page);
    await page.locator('#mode').selectOption('Protected');
    assert.equal(await page.locator('.row').count(), 45);
    await page.locator('#mode').selectOption('Standard');
    assert.equal(await page.locator('.row').count(), 59);
    await page.locator('#mode').selectOption('');
    for (const [code, n] of [['f407ve',34], ['g474rc',35], ['h743zi',35]]) {
      await filter(page, code);
      assert.equal(await page.locator('.row').count(), n);
    }
    await filter(page, '');
    await see(page, '同制品复用', 4);
    await see(page, 'D16 quota', 3);
    await page.locator('#theme').click();
    assert.equal(await page.locator('html').getAttribute('data-tone'), 'dark');
    await page.locator('summary').first().click();
    await snapshot(page, 'dark', 940);
    for (const width of [1440, 1101, 920, 790, 721, 600, 390, 320]) {
      await page.setViewportSize({width, height:980});
      for (const i of [2, 0, 1]) {
        await page.locator('#card-' + i).click();
        if (i < 2) await filter(page, 'UNKNOWN');
        await page.locator('summary').first().click();
        await verifyFit(page);
        if (width === 390 && i === 1) {
          await page.evaluate(() => scrollTo(0, 0));
          await snapshot(page, 'mobile', 960);
        }
      }
    }
    assert.deepEqual(errors, []);
    console.log('PASS both matrices, 104 profiles, scoped filters, keyboard, themes, 8 widths,',
                targets.size, 'local evidence references, no remote assets');
  } finally {
    await browser.close();
  }
}
main().catch(e => { console.error(e); process.exitCode = 1; });
