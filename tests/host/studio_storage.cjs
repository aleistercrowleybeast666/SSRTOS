/* The actual HTML editor and CLI draft/write paths. This never flashes a board. */
const assert = require('node:assert/strict')
module.exports = async ({ page, go, editor, trigger, validate }) => {
  const storage = (owner) =>
    page
      .locator('.page-services .panel')
      .filter({
        has: page.getByRole('heading', { name: owner, exact: true }),
      })
      .last()
  const choose = (name) => page.getByRole('button', { name, exact: true }).first().click()
  const samples = () => storage('samples · card')
  const journal = () => storage('journal · audit')
  const field = (name) => '[data-key="' + name + '"]'
  const issue = () =>
    page.locator('#issue-text').filter({ hasText: 'SS328' }).waitFor({ timeout: 7000 })
  const system = async () => (await editor()).data.model.system
  await go('services')
  assert.equal(await samples().locator(field('buffer_bytes')).inputValue(), '1024')
  await trigger('[data-id=language]')
  await trigger('[data-id=theme]')
  assert.equal(await page.getByRole('heading', { name: 'Asynchronous storage' }).count(), 1)
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark')
  await trigger('[data-id=language]')
  await trigger('[data-id=theme]')
  const fs = samples().locator(field('filesystem'))
  await fs.selectOption('FatFs')
  await issue()
  await fs.selectOption('Raw')
  await validate()
  await fs.selectOption('LittleFs')
  await issue()
  await fs.selectOption('Raw')
  await validate()
  const medium = samples().locator(field('backend'))
  await medium.selectOption('Device')
  assert.equal(await samples().locator(field('device')).count(), 1)
  await issue()
  const hint = (text) => samples().locator('.note').filter({ hasText: text })
  const deadline = samples().locator(field('timeout_ticks'))
  assert.equal(await hint('写入超时后先核对介质').count(), 1)
  assert.equal(await hint('尝试 2 次').count(), 1)
  await trigger('[data-id=language]')
  assert.equal(await hint('at most 2 attempts').count(), 1)
  assert.equal(await hint('After a write timeout').count(), 1)
  await deadline.fill('60')
  await deadline.press('Tab')
  await hint('at most 0 attempts').waitFor({ timeout: 5000 })
  assert.equal(await hint('at most 0 attempts').evaluate((e) => e.classList.contains('warn')), true)
  await deadline.fill('181')
  await deadline.press('Tab')
  await hint('at most 3 attempts').waitFor({ timeout: 5000 })
  await trigger('[data-id=language]')
  await medium.selectOption('Ram')
  assert.equal(await hint('时限须包含排队').count(), 0)
  await samples().locator(field('timeout_ticks')).fill('222')
  await samples().locator(field('buffer_bytes')).fill('2048')
  await journal().locator(field('overflow')).last().selectOption('drop_oldest')
  await journal().locator(field('priority')).last().fill('1')
  await validate()
  await trigger('[data-id=save]')
  const changed = await system()
  assert.equal(changed.services.storage_instances[0].buffer_bytes, 2048)
  assert.equal(changed.services.storage_instances[1].routes[1].priority, 1)
  assert.equal(changed.connections.filter((c) => c.max_age_ticks === 222).length, 2)
  assert.equal(changed.connections[3].overflow, 'drop_oldest')
  assert.equal(changed.connections[4].max_age_ticks, 180)
  await samples().locator('button.danger').first().click()
  await page.locator('#confirm button[value=yes]').click()
  await choose('添加存储实例')
  await storage('store1 · card').getByRole('button', { name: '添加客户', exact: true }).click()
  await storage('store1 · card').getByRole('button', { name: '添加路由', exact: true }).click()
  await storage('store1 · card').locator(field('kind')).selectOption('Binary')
  await validate()
  await trigger('[data-id=save]')
  const added = await system()
  const store = added.services.storage_instances[1]
  assert.equal(store.owner, 'card')
  assert.equal(store.clients[0].app, 'control')
  assert.equal(store.clients[0].write, false)
  assert.equal(store.routes[0].kind, 'Binary')
  assert.equal(added.connections.length, 6)
  assert.equal(
    added.apps.flatMap((a) => a.ports).filter((p) => p.data_type === 'BinaryRecord').length,
    2,
  )
  assert.deepEqual(
    added.apps.map((a) => a.permissions),
    changed.apps.map((a) => a.permissions),
  )
  console.log(
    'PASS bilingual storage, private queues, timeout, missing adapters and grants, add, route, save and reopen',
  )
}
