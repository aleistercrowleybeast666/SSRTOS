// Render with scripts/build-project-guide.ps1 before running. No real clipboard writes.
const path = require('node:path'),
  fs = require('node:fs'),
  assert = require('node:assert/strict')
const { pathToFileURL } = require('node:url'),
  { chromium } = require('playwright-core')
const root = path.resolve(__dirname, '../..')
const fn = path.resolve(process.argv[2] || path.join(root, 'dist/SSRTOS-Project-Start.html'))
const markdown = fs.readFileSync(path.join(root, 'docs/PROJECT_START.md'), 'utf8').replaceAll('\r\n', '\n')
const snippets = [...markdown.matchAll(/\x60{3}[a-z]+\n([\s\S]+?)\n\x60{3}/g)].map((x) => x[1])
const worker = fs
  .readFileSync(path.join(root, 'docs/samples/structure/logger.toml'), 'utf8')
  .replaceAll('\r\n', '\n')
assert(
  snippets.some((s) => s.trim() === worker.trim()),
  'The copyable logger application must match the build-tested example.',
)
async function main() {
  const browser = await chromium.launch({
    channel: 'msedge',
    headless: true,
    args: ['--disable-background-networking', '--no-first-run'],
  })
  try {
    for (const w of [1350, 390, 320, 760]) {
      const page = await browser.newPage({
        viewport: { width: w, height: w > 1000 ? 940 : 840 },
        colorScheme: w === 390 || w === 760 ? 'dark' : 'light',
      })
      const issues = []
      page.on('pageerror', (e) => issues.push(e.message))
      page.on('console', (m) => {
        if (m.type() === 'error') issues.push(m.text().slice(0, 104))
      })
      await page.route('**/*', (route) =>
        route.request().url().startsWith('file:') ? route.continue() : route.abort(),
      )
      await page.addInitScript(() =>
        Object.defineProperty(navigator, 'clipboard', {
          value: {
            writeText: async (s) => {
              window.captured = s
            },
          },
        }),
      )
      await page.goto(pathToFileURL(fn).href)
      assert.equal(await page.locator('main section').count(), 3)
      assert.equal(await page.locator('figure img').count(), 6)
      assert.equal(await page.locator('.sample button').count(), snippets.length)
      assert.equal(await page.locator('a:not([href^="#"])').count(), 0)
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), w)
      for (let n = 0; n < 3; n++) {
        await page.locator('nav a').nth(n).click()
        assert(
          await page
            .locator('main section')
            .nth(n)
            .evaluate(
              (el) =>
                Math.abs(el.getBoundingClientRect().top - document.querySelector('header').offsetHeight) < 5,
            ),
        )
      }
      for (const node of await page.locator('figure img').all()) {
        await node.scrollIntoViewIfNeeded()
        await node.evaluate((i) => i.decode())
        await node.click()
        assert.equal(await page.locator('dialog[open]').count(), 1)
        await page.keyboard.press('Escape')
      }
      for (let n = 0; n < snippets.length; n++) {
        await page.locator('.sample button').nth(n).click()
        assert.equal(await page.evaluate(() => window.captured), snippets[n].trimEnd())
      }
      await page.locator('blockquote button').click()
      assert.match(await page.evaluate(() => window.captured), /不要操作实板/)
      assert.deepEqual(issues, [])
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), w)
      await page.close()
      console.log('PASS offline', w, '3 sections, 6 dialogs, ' + (snippets.length + 1) + ' clipboard checks')
    }
  } finally {
    await browser.close()
  }
}
main().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
