const assert = require('node:assert/strict')
module.exports = async ({ page, go, validate, trigger, editor, screenshot }) => {
  await go('pcb')
  const slot = (name) => page.locator('[data-id=dma-' + name + '] [data-key=dma_rx_slot]')
  for (const [name, n] of [['I2C4', 19], ['SPI6', 24], ['LPUART1', 21], ['USART2', 4]]) {
    const target = page.locator('[data-id=dma-' + name + ']')
    if ((await target.getAttribute('open')) == null) await target.locator('summary').click()
    const field = slot(name)
    assert.equal(await field.inputValue(), String(n))
    const options = await field.locator('option:not([value=""])').allTextContents()
    assert.equal(options.length, n > 16 ? 8 : 16)
    assert(options.every((text) => (n > 16) === /BDMA Ch[0-7].*DMAMUX2.*SRAM4/.test(text)))
  }
  await slot('I2C4').selectOption('24')
  await page.waitForFunction(() => document.querySelector('#issue-text')?.textContent.includes('SS205'))
  await slot('I2C4').selectOption('23')
  await validate()
  await trigger('[data-id=save]')
  assert.equal((await editor()).data.model.hardware.devices.find(d=>d.name==='I2C4').settings.dma_rx_slot,23)
  await slot('I2C4').scrollIntoViewIfNeeded()
  await screenshot('d3-dma')
  console.log('PASS H743 DMA1/2, BDMA, conflict across controllers, move to free SRAM4 channel and save')
}
