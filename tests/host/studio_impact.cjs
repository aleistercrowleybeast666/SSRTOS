/* Real CLI, two isolated Protected builds, no probes. */
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

module.exports = async function impact({ page, go, trigger, project, screenshot, command }) {
  const summary = page.locator('[data-id=impact-summary]')
  const evidence = summary.locator('[data-id=impact-reuse]')
  const names = (caption) =>
    summary
      .locator('tr')
      .filter({ has: page.getByText(caption, { exact: true }) })
      .locator('td .tag')
      .allTextContents()
  const build = async () => {
    await trigger('[data-id=quick-build]')
    assert.equal(
      await page.locator('#issue.error').count(),
      0,
      await page.locator('#issue-text').textContent(),
    )
    await go('verify')
    await trigger('[data-id=report]')
    await summary.getByText('链接后结果', { exact: true }).waitFor()
  }
  await build()
  assert.deepEqual(await names('本次已复用'), [])
  const header = path.join(project, 'tuning.h')
  const source = fs.readFileSync(header, 'utf8')
  assert.match(source, /STEP 3u/)
  fs.writeFileSync(header, source.replace('STEP 3u', 'STEP 7u'))
  await trigger('[data-id=impact]')
  await summary.getByText('构建前估计', { exact: true }).waitFor()
  assert.equal(await page.locator('.digest').count(), 0)
  assert.deepEqual(await names('直接变动'), ['source'])
  assert.deepEqual(await names('接口影响'), ['filter'])
  assert.deepEqual(await names('复查范围'), ['filter', 'source'])
  assert.deepEqual(await names('本次已复用'), [])
  await build()
  const result = await command(['report', project])
  assert(result.ok, JSON.stringify(result))
  const review = result.data.impact
  assert.equal(review.evidence_reused, true, JSON.stringify(review))
  assert.deepEqual(review.reuse.reused, ['clock'])
  for (const [label, key] of [
    ['新增的应用', 'added'],
    ['移除的应用', 'removed'],
    ['接口影响', 'interface_affected'],
    ['资源与时间影响', 'resource_time_affected'],
    ['映像已变', 'changed_component_images'],
    ['映像稳定', 'unchanged_component_images'],
  ]) {
    assert.deepEqual(await names(label), review[key], label)
  }
  assert.deepEqual(await names('复用候选'), review.reuse.candidates)
  assert.deepEqual(await names('本次已复用'), review.reuse.reused)
  await evidence.locator('summary').click()
  assert.deepEqual(JSON.parse(await evidence.locator('pre').innerText()), review.reuse.records)
  await trigger('[data-id=language]')
  await summary.getByText('Post-link result', { exact: true }).waitFor()
  assert.deepEqual(await names('Reused in this build'), ['clock'])
  await page.setViewportSize({ width: 430, height: 840 })
  await evidence.scrollIntoViewIfNeeded()
  await screenshot('reused-load-facts')
  console.log(
    'PASS Protected header change, pre-build dependency closure, stale image removed and clock load facts replayed',
  )
}
