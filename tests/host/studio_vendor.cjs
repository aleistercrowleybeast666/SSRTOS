// Optional local Cube fixture. Only the disposable test project is modified.
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')
module.exports = async ({ page, primary, idle, trigger, go, editor, screenshot }) => {
  const select = (key) => page.locator('.page-migration [data-key="' + key + '"]')
  const button = (id) => page.locator('[data-id="' + id + '"]')
  const confirm = async (yes) => {
    await button('backend-apply').click()
    await page.locator('#confirm[open]').waitFor()
    await page.locator('#confirm button[value=' + (yes ? 'yes' : 'no') + ']').click()
    // <dialog> dispatches close on a later turn. Waiting for a hidden busy
    // bar alone could return before the commit callback even started.
    await page.locator('#confirm[open]').waitFor({ state: 'detached' })
    if (yes) await button('backend-apply').waitFor({ state: 'detached', timeout: 90000 })
    await idle()
  }
  const clean = async () => {
    await idle()
    assert(!(await page.locator('#issue.error').count()), await page.locator('#issue-text').textContent())
  }
  const preview = async () => {
    await trigger('[data-id=backend-plan]')
    await clean()
    await button('backend-apply').waitFor()
  }
  page.setDefaultTimeout(20000)
  await go('migration')
  await clean()
  assert.match(await page.locator('[data-mode=Standard]').textContent(), /PASS/)
  assert.match(await page.locator('[data-mode=Protected]').textContent(), /FAIL/)
  const before = (await editor()).data
  await select('TIM6').selectOption('LL')
  await select('TIM7').selectOption('HAL')
  await preview()
  await confirm(false)
  const snap = path.join(primary, 'drivers', 'stm32')
  assert.equal((await editor()).data.revision, before.revision)
  assert(!fs.existsSync(snap))
  await confirm(true)
  await clean()
  assert.equal(await select('TIM6').inputValue(), 'LL')
  assert.equal(await select('TIM7').inputValue(), 'HAL')
  const selected = (await editor()).data
  assert.deepEqual(selected.model.hardware.vendor.backends, { TIM6: 'LL', TIM7: 'HAL' })
  assert(fs.existsSync(snap))
  await screenshot('mixed-backends')
  await select('TIM6').selectOption('')
  await select('TIM7').selectOption('')
  assert.equal(await select('TIM6').inputValue(), '')
  assert.equal(await select('TIM7').inputValue(), '')
  await preview()
  assert(!/\[vendor\.backends\]/.test(await page.locator('[data-id=vendor-hardware] pre').textContent()))
  await confirm(true)
  await clean()
  assert(!/^\[(hardware\.)?vendor[.\]]/m.test(fs.readFileSync(path.join(primary,'hardware.toml'),'utf8')))
  assert(!(await editor()).data.model.hardware.vendor)
  assert(fs.existsSync(snap))
  await page.locator('.nav-bottom .nav-link').first().click()
  await page.locator('[data-template=protected_device]').click()
  await page.locator('[data-key=newName]').fill('protected_mode')
  await trigger('[data-id=create]')
  await page.locator('.board-banner').waitFor()
  await go('migration')
  await clean()
  assert.match(await page.locator('[data-mode=Protected]').textContent(), /PASS/)
  assert.match(await page.locator('.eligibility').textContent(), /Protected .*UNKNOWN/)
  await select('scope').selectOption('optional')
  assert(await select('TIM6').isDisabled())
  assert(await button('backend-plan').isDisabled())
  await trigger('[data-id=language]')
  await page.setViewportSize({ width: 500, height: 850 })
  await page.locator('.eligibility').scrollIntoViewIfNeeded()
  assert(await page.locator('.page-migration').evaluate((el) => el.scrollWidth <= el.clientWidth + 2))
  await screenshot('protected-eligibility')
  console.log(
    'PASS Standard H743 TIM6 LL + TIM7 HAL, no change on cancel, apply/reopen/remove, retain private snapshots. Protected configuration PASS, no automatic vendor access or physical claim.',
  )
}
