const assert = require('node:assert/strict')

module.exports = async function({page,go,validate,trigger,editor}) {
  await go('pcb')
  const picker=page.locator('[data-key=newDevice]')
  const add=async(name)=>{
    await picker.selectOption(name)
    await page.getByRole('button',{name:'添加实例'}).click()
    return page.locator('.device-card').filter({has:page.getByRole('heading',{name,exact:true})})
  }
  const pin=(d,name)=>d.getByRole('button',{name,exact:true})
  const k=await add('GPIOK')
  assert.equal(await pin(k,'PK8').count(),0)
  await pin(k,'PK7').click()
  const spi=await add('SPI5')
  for(const p of ['PK1','PK0','PJ11','PJ10']) await pin(spi,p).click()
  await validate()
  await trigger('[data-id=save]')
  const hw=(await editor()).data.model.hardware
  assert.equal(hw.pins.PK7,'GPIO_Output')
  assert.equal(hw.pins.PJ10,'SPI5_MOSI')
  assert.equal(hw.pins.PK0,'SPI5_SCK')
  console.log('PASS H743B GPIOK bonded pads and SPI5 on K/J round-trip')
}
