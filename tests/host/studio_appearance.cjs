/* Test presentation switches against the same real CLI/isolated workspace as studio.cjs. */
const assert = require('node:assert/strict')

module.exports = async function appearance({ page, go, screenshot, screens, errors, empty }) {
  const root = page.locator('html')
  const click = (key) => page.locator('[data-id="' + key + '"]').click()
  const board = page.locator('[data-key=board]')
  const wide = page.viewportSize()
  const sizes = [wide, { width: 760, height: 740 }, { width: 434, height: 790 }]
  const problems = []
  async function fit(name) {
    const tooWide = await page.evaluate(() => {
      const selector =
        '#workspace,#topbar,#navigation,.nav-scroll,.home-bar,.project-start,.template-library'
      return Array.from(document.querySelectorAll(selector), (el) => [
        el.className || el.id,
        el.scrollWidth - el.clientWidth,
      ]).filter(([, n]) => n > 2)
    })
    if (tooWide.length) problems.push({ name, tooWide })
  }
  async function english(name) {
    const chinese = await page.evaluate(() => {
      const node = document.querySelector('#workspace')
      return node.innerText.split('\n').filter((x) => /[\u4e00-\u9fff]/.test(x))
    })
    if (chinese.length) problems.push({ name, chinese: chinese.slice(0, 5) })
  }
  const before = await board.inputValue()
  assert.equal(await root.getAttribute('lang'), 'zh-CN')
  assert.equal(await root.getAttribute('data-theme'), 'light')
  await screenshot('blue-zh')
  await click('theme')
  await click('language')
  await click('menu')
  assert.equal(await root.getAttribute('lang'), 'en')
  assert.equal(await root.getAttribute('data-theme'), 'dark')
  assert(await page.locator('#root.compact-nav').count())
  assert(await page.locator('[data-id=save]').isDisabled())
  await page.reload()
  await board.waitFor()
  assert(await page.locator('#root.compact-nav').count())
  assert.equal(await root.getAttribute('lang'), 'en')
  assert.equal(await root.getAttribute('data-theme'), 'dark')
  assert.equal(await board.inputValue(), before)
  await click('menu')
  await page.setViewportSize({ width: 1080, height: 680 })
  assert(await page.locator('.nav-scroll').evaluate((el) => el.scrollHeight <= el.clientHeight))
  await page.setViewportSize(wide)
  await screenshot('blue-en-dark')
  await page.setViewportSize(sizes[2])
  await click('menu')
  assert(await page.locator('#root.drawer-open [data-page=hardware] span').isVisible())
  await page.keyboard.press('Escape')
  assert(!(await page.locator('#root.drawer-open').count()))
  await page.setViewportSize(wide)
  await page.getByRole('button', { name: 'New project', exact: true }).click()
  await page.locator('#template-search').waitFor()
  await screenshot('templates-en')
  await page.locator('#template-search').fill('rust_con')
  assert.equal(await page.locator('[data-template]:visible').count(), 1)
  await page.locator('[data-template=rust_console]').click()
  await page.locator('[data-filter=board]').click()
  assert(await page.locator('#template-empty').isVisible())
  await page.getByRole('button', { name: 'Clear filters' }).click()
  assert.equal(
    await page.locator('[data-template][aria-pressed=true]').getAttribute('data-template'),
    'rust_console',
  )
  await page.locator('[data-filter=timing]').click()
  assert.equal(await page.locator('[data-template=partition]').isVisible(), true)
  await page.locator('[data-key=newName]').fill('Form_Preserved')
  await click('theme')
  await click('language')
  assert.equal(await page.locator('[data-key=newName]').inputValue(), 'Form_Preserved')
  assert.equal(await page.locator('[data-filter=timing]').getAttribute('aria-pressed'), 'true')
  await screenshot('templates-zh')
  for (const size of sizes) {
    await page.setViewportSize(size)
    await fit('home-' + size.width)
  }
  await page.setViewportSize(wide)
  await page.getByRole('button', { name: '返回工程' }).click()
  await click('language')
  await click('theme')
  for (const name of screens) {
    await go(name)
    if (name === 'kernel') {
      const pane = page.locator('[data-id=kernel-tracing]')
      assert(!(await pane.evaluate((el) => el.open)))
      await pane.locator('summary').click()
      await click('theme')
      await click('theme')
      assert(await pane.evaluate((el) => el.open))
    }
    if (name === 'verify') {
      const jobs = page.locator('[data-id=job-samples]')
      assert(!(await jobs.evaluate((el) => el.open)))
      await jobs.locator('summary').click()
      const sample = await jobs.innerText()
      for (const value of [
        '70.250',
        '96.563',
        '78.438',
        '107.250',
        '25.125',
        '30.422',
        'Sample_Run',
        'Adjust_Run',
        'cannot establish WCET',
      ])
        assert(sample.includes(value), value)
      await click('language')
      assert((await jobs.innerText()).includes('实测最大值不能作为 WCET'))
      await click('language')
      assert(await jobs.evaluate((el) => el.open))
      await page.locator('[data-id=bench-samples] summary').click()
      await page.locator('[data-id=wcet-input] summary').click()
      const report = await page.locator('[data-id=bench-samples]').innerText()
      for (const value of ['753.250', '781.625', '342.328', 'Observed maxima', 'Never use'])
        assert(report.includes(value), value)
      await page.locator('[data-id=bench-samples]').evaluate((el) => el.scrollIntoView())
    }
    if (name !== 'toml') await english(name)
    await screenshot('en-' + name)
    for (const size of sizes) {
      await page.setViewportSize(size)
      await fit(name + '-' + size.width)
    }
    if (['hardware', 'verify', 'connections'].includes(name)) await screenshot('mobile-' + name)
    await page.setViewportSize(wide)
  }
  await go('hardware')
  await board.fill('硬件')
  await click('language')
  await click('theme')
  assert.equal(await board.inputValue(), '硬件')
  assert(await page.locator('[data-id=save]').isEnabled())
  await go('toml')
  const source = page.locator('#source')
  const raw = await source.inputValue()
  await source.evaluate((el) => el.setSelectionRange(4, 10))
  await click('language')
  await click('theme')
  assert.equal(await source.inputValue(), raw)
  assert.deepEqual(await source.evaluate((el) => [el.selectionStart, el.selectionEnd]), [4, 10])
  await click('theme')
  await click('language')
  await page.reload()
  await board.waitFor()
  assert.equal(await board.inputValue(), before)
  empty(true)
  await page.reload()
  await page.locator('[data-id=launch-new]').click()
  await page.locator('#template-search').waitFor()
  assert.equal(await page.locator('[data-page]').count(), 0)
  assert(await page.locator('[data-id=create]').isEnabled())
  await click('theme')
  await click('language')
  await english('empty-project')
  await click('theme')
  await click('language')
  empty(false)
  await page.reload()
  await board.waitFor()
  assert.equal(await board.inputValue(), before)
  assert.deepEqual(errors, [])
  assert.deepEqual(problems, [])
  console.log(
    'PASS ' + screens.length + ' English pages in dark mode at three widths, local preferences, searchable templates, draft and selection retention',
  )
}
