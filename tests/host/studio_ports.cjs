/* Edit the same fixed-size message through the form, topics and on-disk CLI model. */
const assert = require('node:assert/strict')

module.exports = async function ports({ page, go, trigger, screenshot, validate, editor }) {
  await page.getByRole('button', { name: '新建工程' }).click()
  await page.locator('[data-template=protected_records]').click()
  await page.locator('[data-key=newName]').fill('typed_sample')
  await trigger('[data-id=create]')
  await page.locator('.board-banner').waitFor()
  await go('apps')
  await page.getByRole('button', { name: '端口', exact: true }).click()
  const selectApp = async (name) => page.locator('.app-item').filter({ hasText: name }).click()
  const field = (key, index = 0) => page.locator(`[data-key=${key}]`).nth(index)
  const issue = (code) => page.locator('#issue.error').filter({ hasText: code }).waitFor()
  const card = page
    .locator('.inner-card')
    .filter({ has: page.locator('[data-key=data_type]') })
    .first()
  const type = field('data_type')
  const width = field('message_bytes')
  const version = field('schema_version')
  const name = field('recordName')
  await selectApp('publisher')
  assert.equal(await name.inputValue(), 'Telemetry')
  assert.equal(await width.inputValue(), '64')
  assert.equal(await version.inputValue(), '3')
  assert.deepEqual((await card.locator('.checks label').allTextContents()).sort(), [
    'Buffer',
    'Queue',
    'State',
  ])
  await version.fill('4')
  await issue('SS320')
  await go('connections')
  await page.locator('.link-item').first().click()
  await page.getByText('两端的类型名、长度和格式版本必须一致。').waitFor()
  await go('apps')
  await width.fill('513')
  await issue('SS315')
  await type.selectOption('u8')
  assert.equal(await width.count(), 0)
  assert.equal(await version.count(), 0)
  assert.deepEqual(await card.locator('.checks label').allTextContents(), ['Stream'])
  await type.selectOption('@record')
  await name.fill('telemetry')
  await version.fill('3')
  await card.getByRole('checkbox', { name: 'Queue' }).check()
  await issue('SS320')
  await name.fill('Telemetry')
  await validate()
  const setWidth = async (size) => {
    for (const [app, count] of [
      ['publisher', 1],
      ['candidate', 1],
      ['supervisor', 2],
    ]) {
      await selectApp(app)
      for (let index = 0; index < count; index++) await field('message_bytes', index).fill(String(size))
    }
  }
  await setWidth(512)
  await issue('SS326')
  const contract = page.locator('[data-id=port-contract]')
  await go('connections')
  await page.locator('.link-item').nth(1).click()
  assert((await contract.innerText()).includes('1536 / 1024 B'))
  await go('apps')
  await setWidth(80)
  await validate()
  const size = page.viewportSize()
  await page.setViewportSize({ width: 434, height: 790 })
  assert((await page.locator('#workspace').evaluate((e) => e.scrollWidth - e.clientWidth)) < 3)
  await page.setViewportSize(size)
  await screenshot('fixed-message')
  await trigger('[data-id=save]')
  const sys = (await editor()).data.model.system
  const outputs = sys.apps[0].ports
  assert.equal(outputs[0].data_type, 'Telemetry')
  assert.equal(outputs[0].message_bytes, 80)
  assert.equal(outputs[0].schema_version, 3)
  assert.equal(sys.apps[1].ports[1].message_bytes, 64)
  assert.equal(sys.connections.filter((c) => c.shared).length, 2)
  await go('connections')
  await page.locator('.link-item').nth(1).click()
  assert((await contract.innerText()).includes('240 / 1024 B'))
  assert((await page.locator('[data-end="@latest"]').getAttribute('title')).includes('80 B · v3'))
  await trigger('[data-id=language]')
  await contract.filter({ hasText: 'Total per publication' }).waitFor()
  assert(
    await contract
      .locator('.tag')
      .evaluateAll((tags) => tags.every((t) => t.scrollWidth <= t.clientWidth)),
  )
  const labels = await page
    .locator('.wire text')
    .evaluateAll((tags) => tags.map((t) => t.getBoundingClientRect().toJSON()))
  for (const [i, current] of labels.entries())
    for (const earlier of labels.slice(0, i))
      assert(
        current.left >= earlier.right ||
          current.right <= earlier.left ||
          current.top >= earlier.bottom ||
          current.bottom <= earlier.top,
        'overlapping route labels',
      )
  await screenshot('fixed-topic')
  await trigger('[data-id=language]')
  await go('apps')
  await page.getByRole('button', { name: '线程', exact: true }).click()
  await go('hardware')
  console.log(
    'PASS fixed-size port types, scalar reset, case/version/size mismatches, shared topic fanout and save',
  )
}
