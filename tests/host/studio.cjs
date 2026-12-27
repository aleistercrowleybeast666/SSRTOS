/* Test our built static editor with the real CLI, using the same messages as
   both hosts. No user browser profile, probes, UI workspaces or network. */
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { spawn } = require('node:child_process')
const { chromium } = require('playwright-core')
const root = path.resolve(__dirname, '../..')
const cli = process.env.SSRTOS_CLI || path.join(root, 'target/debug/ss.exe')
const evidence = path.join(process.env.TEMP, 'ss-studio-views')
fs.mkdirSync(evidence, { recursive: true })
const workspace = fs.mkdtempSync(path.join(process.env.TEMP, 'ss-editor-'))
const primary = path.join(workspace, 'test_console')
const fatCardTest=process.argv.includes('--fat-card')
const tierPack=process.argv.includes('--tier-b-pack')
const vendorTest=process.argv.includes('--vendor') || tierPack
const cortexOnly = process.argv.includes('--cortex-m')
let project = primary
const mapTest = process.argv.includes('--project-map')
let emptyWindow = mapTest
let pendingReports = 0
let corruptReport = false
let checkReportOrder = false
let overlap = false
function command(args, input) {
  return new Promise((resolve, reject) => {
    const child = spawn(cli, [...args, '--json'], {
      cwd: root,
      windowsHide: true,
      env: { ...process.env, SSRTOS_SDK: root },
    })
    const out = [],
      err = []
    child.stdout.on('data', (b) => out.push(b))
    child.stderr.on('data', (b) => err.push(b))
    child.once('error', reject)
    child.once('close', () => {
      try {
        resolve(JSON.parse(Buffer.concat(out).toString('utf8')))
      } catch (e) {
        reject(new Error(`${args} ${e} ${Buffer.concat(err)}`))
      }
    })
    child.stdin.end(input ? JSON.stringify(input) : '')
  })
}
async function message(p) {
  const ok = (data) => ({ id: p.id, ok: true, data })
  if (p.op === 'init')
    return ok({
      host: 'WebView2 · 自动检查',
      project: emptyWindow ? undefined : project,
      page: mapTest ? undefined : 'hardware',
    })
  if (p.op === 'pick' && mapTest) return ok({ project })
  if (p.op === 'new') {
    const dest = path.join(workspace, p.data.name)
    const r = await command(['new', dest, p.data.template, '--shared-sdk', ...(p.data.appFolders ? ['--app-folders'] : []), ...(p.data.mcu ? ['--mcu', p.data.mcu] : [])])
    if (r.ok) project = dest
    return { id: p.id, ...r }
  }
  if (p.op === 'studio') {
    const args = ['studio', p.action]
    if (['assess-ioc','create'].includes(p.action)) args.push('--ioc',path.resolve(root,process.argv.includes('--tier-b')?'tests/host/fixtures/l476-reference.ioc':process.argv.includes('--quad')?'tests/host/fixtures/g474-quad.ioc':process.argv.includes('--g431')?'tests/host/fixtures/g431-small.ioc':process.argv.includes('--drd')?'tests/host/fixtures/c071-usb.ioc':process.argv.includes('--otg')?'tests/host/fixtures/h743-usb.ioc':'tests/host/fixtures/reference.ioc'))
    if (p.action === 'create') args.push('--parent',workspace)
    if (p.action==='create-card'){
      assert(fatCardTest && process.env.SS_TEST_FATFS)
      args.push('--asset',process.env.SS_TEST_FATFS,'--parent',workspace)
    }
    if (['assess-project','sdk-status','vendor','vendor-clear','sdk-upgrade','sdk-rollback'].includes(p.action)) args.push('--project',project)
    if (p.action==='vendor') {
      assert(vendorTest && process.env.SS_TEST_PACK)
      args.push('--asset',process.env.SS_TEST_PACK)
    }
    if (p.apply) {
      assert(p.action==='create'||(p.action==='create-card'&&fatCardTest)||(vendorTest && ['vendor','vendor-clear'].includes(p.action)&&project===primary), 'Only allow creation and explicit test project previews to write')
      args.push('--apply')
    }
    const reply=await command(args,p.data)
    if (['create','create-card'].includes(p.action) && reply.ok && reply.data?.created) project=reply.data.project
    return {id:p.id,...reply}
  }
  const importFile=path.join(root,'tests/host/fixtures',process.argv.includes('--reimport')?'h743-upper.ioc':'reference.ioc')
  if (p.op === 'ioc')
    return {
      id: p.id,
      ...(await command(['import-ioc', importFile, project])),
    }
  if (['ioc-review','ioc-apply'].includes(p.op)) {
    const args=['studio','reimport','--ioc',importFile,'--project',project]
    if(p.op==='ioc-apply') args.push('--apply')
    return {id:p.id,...(await command(args,p.data))}
  }
  if (p.op === 'bench') {
    assert(!p.execute)
    const args = [p.action, project]
    const keys =
      p.action === 'monitor'
        ? ['port', 'baud', 'seconds', 'send']
        : p.action === 'observe'
          ? ['adapter', 'probe', 'seconds']
          : ['adapter', 'probe']
    for (const key of keys)
      if (p.data[key] !== '' && p.data[key] !== undefined) args.push('--' + key, String(p.data[key]))
    if (p.action === 'observe' && p.data.halt === true) args.push('--halt-check')
    return { id: p.id, ...(await command(args)) }
  }
  if (p.op !== 'cli') return ok(null)
  if (p.action === 'source-read') return {id:p.id,...(await command(['source',project,'--read',p.data.path]))}
  if (p.action === 'source-edit') return {id:p.id,...(await command(['source',project,'--edit'],p.data))}
  if (p.action === 'driver-preview') {
    assert(!p.apply)
    return {
      id: p.id,
      ...(await command([
        'driver',
        'add',
        project,
        p.data.manifest,
        '--app',
        p.data.owner,
        ...(p.data.grant ? ['--grant'] : []),
      ])),
    }
  }
  const timing = p.action.startsWith('realtime')
  const args = p.action === 'port-check' ? ['port', 'check'] : [timing ? 'realtime' : p.action]
  if (p.action === 'catalog' && p.compactDevices && !process.argv.includes('--legacy-catalog')) args.push('--compact-devices')
  if (!['catalog', 'doctor'].includes(p.action)) args.push(project)
  assert(!('dev' in p), 'the CLI reads the mode from the project')
  if (timing && p.action.includes('-matrix')) args.push('--matrix')
  if (timing && p.action.endsWith('-check')) args.push('--check')
  if (p.sim) args.push('--simulation')
  if (p.apply) args.push('--apply')
  if (timing && pendingReports) overlap = true
  if (checkReportOrder && p.action === 'report') {
    ++pendingReports
    try {
      await new Promise((resolve) => setTimeout(resolve, 700))
      return { id: p.id, ...(await command(args, p.data)) }
    } finally {
      --pendingReports
    }
  }
  const reply = await command(args, p.data)
  // Exercise the UI response to a damaged record without changing the on-disk evidence.
  if (corruptReport && p.action === 'report' && reply.ok) {
    const v = reply.data.verification
    if (corruptReport === 'duplicate') v.checks.push(v.checks[0])
    else if (corruptReport === 'missing') v.checks = v.checks.filter((c) => c.id !== 'hardware')
    else if (corruptReport === 'scope') v.scopes.platform = 'PASS'
    else v.checks.find((c) => c.id === 'image').status = 'UNKNOWN'
  }
  return { id: p.id, ...reply }
}
async function main() {
  if (vendorTest) assert(process.env.SS_TEST_PACK, 'Set SS_TEST_PACK to the matching local STM32Cube package')
  const template = process.argv.includes('--storage') ? 'dual_storage' : process.argv.includes('--impact')
    ? 'incremental'
    : process.env.SS_TEST_TEMPLATE || 'components'
  const profiles = {
    '--afio': ['minimal','--ioc',path.join(root,'tests/host/fixtures/f103-afio.ioc'),
      '--enable','USART1,USART2,USART3,TIM1,TIM2,TIM3,TIM4,I2C1','--endpoints','I2C1=0x52'],
    '--alternate': ['minimal','--ioc',path.join(root,'tests/host/fixtures/c071-af.ioc'),
      '--enable','SPI1,I2C1,USART1,TIM3','--endpoints','I2C1=0x52'],
    '--reimport': ['minimal','--mcu','STM32H743BIT6'],
    '--upper-ports': ['minimal','--mcu','STM32H743BIT6'],
    '--g431': ['components', '--mcu', 'STM32G431RBT6'],
    '--bdma': ['minimal', '--ioc', path.join(root,'tests/host/fixtures/h743-bdma.ioc'), '--ldo',
      '--enable', 'SPI6,I2C4,LPUART1,USART2', '--endpoints', 'I2C4=0x52'],
    '--f411-spi': ['components','--mcu','STM32F411CEU6'],
    '--compact-m0': ['minimal','--mcu','STM32C071FBP6'],
    '--compact-chip': ['minimal','--mcu','STM32F401CCU6'],
    '--tier-b-pack': ['minimal','--mcu','STM32F446RET6'],
    '--vendor': ['minimal','--mcu','STM32H743ZGT6'],
  }
  for(const opt of ['--fmc','--internal-data','--lptim','--sleep','--raster','--single-spi','--multics'])
    profiles[opt] = ['components','--mcu','STM32H743ZIT6']
  const flags = Object.keys(profiles).find(k=>process.argv.includes(k))
  const created = await command(['new', primary, ...(profiles[flags] ?? [template]), '--shared-sdk'])
  assert(created.ok, JSON.stringify(created))
  const browser = await chromium.launch({
    channel: 'msedge',
    headless: true,
    args: ['--disable-background-networking', '--no-first-run'],
  })
  try {
    const page = await browser.newPage({
      viewport: { width: 1430, height: 900 },
      deviceScaleFactor: 1,
    })
    await page.route('**/*', (r) => (r.request().url().startsWith('file:') ? r.continue() : r.abort()))
    const errors = []
    page.on('pageerror', (e) => {
      console.error(e)
      errors.push(e.message)
    })
    page.on('console', (e) => {
      if (e.type() === 'error') {
        console.error(e.text())
        errors.push(e.text())
      }
    })
    await page.exposeFunction('ssEditorBackend', message)
    await page.addInitScript(() => {
      window.chrome ??= {}
      const listeners = []
      window.chrome.webview = {
        addEventListener: (_evt, cb) => listeners.push(cb),
        postMessage: (p) => {
          window.ssEditorBackend(p).then((data) => {
            if (data.id) for (const cb of listeners) cb({ data })
          })
        },
      }
    })
    page.setDefaultTimeout(8000)
    await page.goto(pathToFileURL(path.join(root, 'tools/studio/out/web/index.html')).href)
    const screenshot = async (name) => page.screenshot({ path: path.join(evidence, name + '.png') })
    const idle = async () => page.locator('#busy').waitFor({ state: 'hidden', timeout: 90000 })
    const go = async (pageName) => {
      await idle()
      const group = {drivers:'structure',kernel:'apps',services:'apps',timing:'apps',permissions:'apps',pcb:'hardware',migration:'hardware',clock:'hardware',environment:'build',analysis:'build',verify:'build',toml:'code'}[pageName]
      if (pageName === 'connections') {
        if (!(await page.locator('.page-connections').count())) {
          await go('structure')
          await page.locator('[data-id="map-edit"]').click()
        }
      } else if (group) {
        if (!(await page.locator('[data-subpage="'+pageName+'"]').count())) {
          await page.locator('[data-page="'+group+'"]').click()
          await idle()
        }
        await page.locator('[data-subpage="'+pageName+'"]').click()
      } else await page.locator('[data-page="'+pageName+'"]').click()
      await page.locator(`.page-${pageName}`).waitFor()
      await idle()
    }
    const validate = async () => {
      await page.waitForFunction(() =>
        document.querySelector('#status')?.textContent.includes('配置就绪'),
      )
      assert(
        !(await page.locator('#issue.error').count()),
        await page.locator('#issue-text').textContent(),
      )
    }
    const trigger = async (selector) => {
      await page.locator(selector).first().click()
      await idle()
      if (selector === '[data-id=create]' && !mapTest && await page.locator('.page-structure').isVisible())
        await go('hardware')
    }
    if (mapTest) {
      await require('./studio_map.cjs')({page, go, trigger, screenshot, idle, validate, command, errors,
        current:()=>project, choose:p=>{ project=p; emptyWindow=false }, workspace, primary})
      return
    }
    await page.locator('.board-banner').waitFor()
    const form = {
      page,
      go,
      trigger,
      screenshot,
      validate,
      editor: () => command(['editor', project]),
    }
    if(process.argv.includes('--f411-spi')){
      await require('./studio_f411.cjs')({...form,idle})
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--compact-m0')){
      await require('./studio_m0.cjs')({...form,idle})
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--compact-chip')){
      await require('./studio_compact.cjs')({...form,idle})
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--drd')){
      await require('./studio_drd.cjs')({...form,idle})
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--otg')){
      await require('./studio_usb.cjs')({...form,idle})
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--internal-data')){
      await require('./studio_iflash.cjs')(form)
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--multics')){
      await require('./studio_multics.cjs')(form)
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--afio')){
      await go('pcb')
      const serial=page.locator('.device-card').filter({has:page.getByRole('heading',{name:'USART2',exact:true})})
      const pin=name=>serial.locator('button').filter({hasText:new RegExp('^'+name+'$')})
      assert.match(await serial.innerText(),/可用 AFIO 组合.*PD5/)
      assert(await pin('PA2').isDisabled())
      await pin('PD6').click()
      assert(await pin('PA3').isDisabled())
      await pin('PD5').click()
      assert(await pin('PA3').isEnabled())
      await pin('PA3').click()
      assert(await pin('PD5').isDisabled())
      await pin('PA2').click()
      await validate()
      await trigger('[data-id=save]')
      const hw=(await form.editor()).data.model.hardware
      assert.equal(hw.pins.PA3,'USART2_RX')
      assert.equal(hw.pins.PA2,'USART2_TX')
      assert.equal(hw.pins.PD5,undefined)
      assert.deepEqual(errors,[])
      console.log('PASS F103 AFIO groups, no split pair and reviewed reassignment')
      return
    }
    if(process.argv.includes('--alternate')){
      await go('pcb')
      const card=name=>page.locator('.device-card').filter({has:page.getByRole('heading',{name,exact:true})})
      const spi=card('SPI1')
      const select=spi.locator('select[data-key=PB6]')
      assert.equal(await select.inputValue(),'SPI1_MISO')
      for(const [signal,af] of [['SCK',10],['MISO',9],['MOSI',8]]) {
        const option=select.locator('option[value=SPI1_'+signal+']')
        assert.equal(await option.textContent(),signal+' · AF'+af)
      }
      assert.equal(await card('I2C1').locator('select[data-key=PB7]').inputValue(),'I2C1_SCL')
      assert.equal(await card('TIM3').locator('select[data-key=PA8]').inputValue(),'TIM3_CH4')
      assert(await card('I2C1').getByRole('button',{name:/PB6.*其他实例已占用/}).isDisabled())
      await spi.getByRole('button',{name:'PA5',exact:true}).click()
      await select.selectOption('SPI1_SCK')
      await spi.getByRole('button',{name:'PA6',exact:true}).click()
      await validate()
      await trigger('[data-id=save]')
      const hw=(await form.editor()).data.model.hardware
      assert.equal(hw.pins.PB6,'SPI1_SCK')
      assert.equal(hw.pins.PA6,'SPI1_MISO')
      assert.equal(hw.pins.PA5,undefined)
      assert.deepEqual(errors,[])
      console.log('PASS C071 same-pad AF change, I2C/TIM round-trip and controller ownership')
      return
    }
    if(process.argv.includes('--reimport')){
      await go('pcb')
      const pick = async () => {
        await page.locator('[data-id=import-ioc]').click()
        await page.locator('[data-id=ioc-review]').waitFor()
        await idle()
      }
      const ldo = page.locator('[data-id=reimport-board] [data-key=ldo]')
      const apply = page.locator('[data-id=ioc-apply]')
      await pick()
      assert.match(await page.locator('#workspace').innerText(),/45000000/)
      assert(await apply.isDisabled())
      await ldo.check()
      assert(await apply.isDisabled())
      await trigger('[data-id=ioc-review]')
      assert(await apply.isEnabled())
      await page.getByRole('button',{name:'取消',exact:true}).click()
      assert.equal((await form.editor()).data.model.hardware.pins?.PJ8,undefined)
      await pick()
      assert(!await ldo.isChecked())
      await ldo.check()
      await trigger('[data-id=ioc-review]')
      await page.locator('[data-key=keep_clock]').check()
      assert(await apply.isDisabled())
      await page.locator('[data-key=keep_clock]').uncheck()
      await apply.click()
      await page.locator('#confirm button[value=yes]').click()
      await idle()
      const written=(await form.editor()).data.model.hardware
      assert.equal(written.clock.options.confirm_ldo,true)
      assert.equal(written.pins.PJ8,'UART8_TX')
      assert.deepEqual(errors,[])
      console.log('PASS H743 repeated import, LDO, stale choices, cancellation and reviewed write')
      return
    }
    if(process.argv.includes('--upper-ports')){
      await require('./studio_upper.cjs')({...form,idle})
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--quad')){
      await require('./studio_quad.cjs')({...form,idle})
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--g431')){
      await require('./studio_g431.cjs')({...form,idle})
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--v1-dma')){
      await go('pcb')
      const i=page.locator('.device-card').filter({has:page.getByRole('heading',{name:'I2C1',exact:true})})
      await i.locator('details[data-id=dma-I2C1] summary').click()
      const k = name => i.locator('[data-key='+name+']')
      await k('dma_tx').check()
      await k('dma_rx').check()
      await go('permissions')
      await page.locator('.inner-card').filter({hasText:'I2C1'}).locator('.checks').getByLabel('dma',{exact:true}).check()
      await validate()
      await go('pcb')
      await k('dma_rx_slot').selectOption('1')
      await k('dma_tx_slot').selectOption('7')
      await page.locator('#issue.error').filter({hasText:'DMA'}).waitFor()
      await k('dma_tx_slot').selectOption('8')
      await validate()
      assert.match(await page.locator('#dma-plan').innerText(), /TX #8 · DMA1 S7 \/ Ch1/)
      assert.match(await page.locator('#dma-plan').innerText(), /RX #1 · DMA1 S0 \/ Ch1/)
      await trigger('[data-id=save]')
      const dev=(await form.editor()).data.model.hardware.devices.find(d=>d.name==='I2C1')
      assert.equal(dev.settings.dma_rx_slot,1)
      assert.equal(dev.settings.dma_tx_slot,8)
      assert.deepEqual(errors,[])
      console.log('PASS F407 legacy I2C DMA, reserved USART2 stream, explicit route and grants')
      return
    }
    if(process.argv.includes('--bdma')){
      await require('./studio_bdma.cjs')(form)
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--single-spi')){
      await require('./studio_single.cjs')(form)
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--raster')){
      await require('./studio_raster.cjs')(form)
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--sleep')){
      await go('hardware')
      const opt = k => page.locator('[data-key="'+k+'"]')
      assert.equal(await opt('manage_sleep').isChecked(),false)
      await opt('manage_sleep').check()
      assert(await opt('gate_unused').isChecked())
      await opt('keep').fill('SPI6, UART8')
      await opt('gate').fill('TIM5')
      await page.locator('#issue.error').filter({hasText:'TIM5'}).waitFor()
      await opt('gate').fill('TIM12')
      await validate()
      await trigger('[data-id=save]')
      assert.deepEqual((await form.editor()).data.model.hardware.sleep_clocks,
        {gate_unused:true,keep:['SPI6','UART8'],gate:['TIM12']})
      await opt('manage_sleep').uncheck()
      await trigger('[data-id=save]')
      assert.equal((await form.editor()).data.model.hardware.sleep_clocks,undefined)
      assert.deepEqual(errors,[])
      console.log("PASS H743 sleep clocks, reserved timer guard, save, reload and opt-out")
      return
    }
    if(process.argv.includes('--lptim')){
      await require('./studio_lptim.cjs')(form)
      assert.deepEqual(errors,[])
      return
    }
    if(process.argv.includes('--fmc')){
      await require('./studio_fmc.cjs')(form)
      assert.deepEqual(errors,[])
      return
    }
    if(fatCardTest){
      await require('./studio_fat_card.cjs')({...form,command,idle,current:()=>project})
      assert.deepEqual(errors,[])
      return
    }
    if (tierPack) {
      await require('./studio_tier_b_pack.cjs')({...form,command,primary,idle})
      assert.deepEqual(errors,[])
      return
    }
    if(vendorTest) {
      await require('./studio_vendor.cjs')({...form,primary,idle})
      assert.deepEqual(errors,[])
      return
    }
    if (process.argv.includes('--stm32-modes')) {
      await require('./studio_modes.cjs')({...form,command,idle,current:()=>project})
      assert.deepEqual(errors,[])
      return
    }
    if (process.argv.includes('--tier-b')) {
      await require('./studio_tier_b.cjs')({...form,command,idle,current:()=>project})
      assert.deepEqual(errors,[])
      return
    }
    if (process.argv.includes('--workbench')) {
      await require('./studio_workbench.cjs')({...form,command,idle,current:()=>project})
      assert.deepEqual(errors,[])
      return
    }
    if (process.argv.includes('--storage')) {
      await require('./studio_storage.cjs')({...form, project, command, idle})
      assert.deepEqual(errors,[])
      return
    }
    if (process.argv.includes('--code')) {
      await require('./studio_source.cjs')({...form, project,command,idle})
      assert.deepEqual(errors,[])
      return
    }
    const ports = () => require('./studio_ports.cjs')(form)
    const busCases = () => require('./studio_devices.cjs')(form)
    if (process.argv.includes('--ports') || process.argv.includes('--devices')) {
      if (process.argv.includes('--ports')) await ports()
      if (process.argv.includes('--devices')) await busCases()
      assert.deepEqual(errors, [])
      return
    }
    if (process.argv.includes('--impact')) {
      await require('./studio_impact.cjs')({ ...form, project, command })
      assert.deepEqual(errors, [])
      return
    }
    const budgetTrace = async () => {
      await go('kernel')
      const field = page.locator('[data-key=traceMode]')
      const trace = field.locator('option[value=budget_trace]')
      const file = () => fs.readFileSync(path.join(project, 'system.toml'), 'utf8')
      assert.equal(await trace.count(), 0)
      await trigger('[data-id=protected]')
      await page.locator('[data-id=kernel-tracing] summary').click()
      assert.equal(await trace.count(), 1)
      assert.equal(await field.inputValue(), 'off')
      await field.selectOption('budget_trace')
      await page.locator('[data-id=kernel-tracing]').filter({ hasText: '16,480 B' }).waitFor()
      await validate()
      await trigger('[data-id=save]')
      assert.match(file(), /budget_trace\s*=\s*true/)
      const sim = await command(['test', project])
      assert.equal(sim.ok, false)
      assert.match(JSON.stringify(sim), /SS512/)
      await field.selectOption('off')
      await validate()
      await trigger('[data-id=save]')
      assert.doesNotMatch(file(), /budget_trace\s*=/)
      await field.selectOption('budget_trace')
      await trigger('[data-id=standard]')
      assert.equal(await trace.count(), 0)
      assert.equal(await field.inputValue(), 'off')
      console.log(
        'PASS TIM5 budget_trace, physical-only selection, simulated target rejection and default omission',
      )
    }
    if (process.argv.includes('--budget-trace')) {
      await budgetTrace()
      assert.deepEqual(errors, [])
      return
    }
    const checkPort = async () => {
      await trigger('[data-id=port-check]')
      const result = (await command(['port', 'check', project])).data
      const review = page.locator('[data-id=port-review]')
      const statuses = review.locator('[data-id=port-summary] .tag')
      assert.equal(result.hardware_status, 'UNKNOWN')
      assert.deepEqual(await statuses.allTextContents(), [
        'PASS',
        result.capabilities?.status ?? 'UNKNOWN',
        'UNKNOWN',
      ])
      if (result.capabilities) {
        await review.locator('[data-id=target-checks] summary').click()
        const rows = review.locator('[data-id=target-checks] tbody tr')
        assert.equal(await rows.count(), Object.keys(result.capabilities.checks).length)
        const context = rows.filter({ hasText: 'context_switch' })
        assert.equal(
          await context.locator('.tag').innerText(),
          result.capabilities.checks.context_switch.status,
        )
        const timer = result.capabilities.budget_timer
        if (timer) assert((await review.innerText()).includes(`${timer.name} CH${timer.channel}`))
        await review.locator('[data-id=port-impact] summary').click()
        assert((await review.innerText()).includes(result.port_impact.review))
      }
      await review.locator('[data-id=board-steps] summary').click()
      assert.equal(await review.locator('li').count(), result.requires_bench.length)
      await trigger('[data-id=language]')
      await review.getByText('Hardware evidence', { exact: true }).waitFor()
      await review.evaluate((el) => el.scrollIntoView({ block: 'start' }))
      const badges = review.locator('[data-id=target-checks] td .tag')
      assert(
        await badges.evaluateAll((tags) =>
          tags.every(
            (tag) => tag.scrollWidth <= tag.clientWidth && tag.getBoundingClientRect().height < 30,
          ),
        ),
      )
      await screenshot('port-review')
      const size = page.viewportSize()
      await page.setViewportSize({ width: 434, height: 790 })
      assert((await page.locator('#workspace').evaluate((e) => e.scrollWidth - e.clientWidth)) < 3)
      await page.setViewportSize(size)
      await trigger('[data-id=language]')
      await page.locator('[data-key=board]').fill('Changed')
      assert(await review.isHidden(), 'dirty port check remained visible')
      await page.reload()
      await page.locator('.board-banner').waitFor()
      console.log(
        'PASS port checklist, separate board status and stale result invalidation, schema',
        result.capabilities?.schema ?? 'legacy',
      )
    }
    if (process.argv.includes('--port-check')) {
      await checkPort()
      assert.deepEqual(errors, [])
      return
    }
    const screens = [
      'structure',
      'drivers',
      'hardware',
      'pcb',
      'clock',
      'migration',
      'environment',
      'kernel',
      'apps',
      'connections',
      'permissions',
      'timing',
      'services',
      'build',
      'analysis',
      'verify',
      'debug',
      'code',
      'toml',
    ]
    await require('./studio_appearance.cjs')({
      page,
      go,
      screenshot,
      screens,
      errors,
      empty: (value) => {
        emptyWindow = value
      },
    })
    if (process.env.SS_STUDIO_APPEARANCE_ONLY === '1') return
    await checkPort()
    for (const name of screens) {
      await go(name)
      await screenshot(name)
      const excess = await page.locator('#workspace').evaluate((el) => el.scrollWidth - el.clientWidth)
      assert(excess < 3, `${name} horizontal overflow ${excess}`)
    }
    console.log('PASS all '+ screens.length +' editor pages rendered with the CLI snapshot')
    await go('hardware')
    await page.locator('[data-key=board]').fill('测试 · WebView')
    await validate()
    await go('toml')
    await page.getByRole('button', { name: 'hardware.toml', exact: true }).click()
    assert((await page.locator('#source').inputValue()).includes('测试 · WebView'))
    await trigger('[data-id=save]')
    assert(fs.readFileSync(path.join(primary, 'hardware.toml'), 'utf8').includes('测试 · WebView'))
    await go('apps')
    const priority = page.locator('[data-key=priority]').first()
    await priority.fill('32')
    await page.locator('#issue-text').filter({ hasText: 'SS312' }).waitFor()
    await priority.fill('7')
    await validate()
    await trigger('[data-id=save]')
    console.log('PASS form to TOML to disk, invalid priority diagnostics and repair')
    await go('connections')
    await page.locator('.link-item').first().click()
    await page.getByRole('button', { name: '删除连接', exact: true }).click()
    assert.equal(await page.locator('g.wire:not(.publisher)').count(), 0)
    const a = page.locator('.socket.out').first(),
      b = page.locator('.socket.in').first()
    await a.dragTo(b)
    await page.locator('.wire.chosen').waitFor()
    const drag = page.locator('[data-drag]').first()
    const box = await drag.boundingBox()
    await page.mouse.move(box.x + 35, box.y + 17)
    await page.mouse.down()
    await page.mouse.move(box.x + 80, box.y + 104, { steps: 6 })
    await page.mouse.up()
    assert((await drag.boundingBox()).y > box.y + 50)
    await page.getByRole('button', { name: '新增 Bus', exact: true }).click()
    await page.locator('.topic-node').waitFor()
    await page.locator('.link-item').first().click()
    await page.locator('[data-key=from]').selectOption('@bus1')
    await validate()
    await trigger('[data-id=save]')
    assert(fs.readFileSync(path.join(primary, 'system.toml'), 'utf8').includes('@bus1'))
    console.log('PASS socket reconnection, moving an app, creating and subscribing to a topic')
    await page.getByRole('button', { name: '布局', exact: true }).click()
    await screenshot('routed')
    await go('kernel')
    await trigger('[data-id=protected]')
    assert(await page.locator('[data-key=mpu]').isDisabled())
    await go('build')
    for (const key of ['opt', 'lean', 'impact', 'lto'])
      assert(await page.locator(`[data-key=${key}]`).isDisabled())
    await go('toml')
    await page.locator('.raw-editor .btn').filter({ hasText: '重新载入' }).click()
    await page.locator('#confirm button[value=yes]').click()
    await idle()
    await go('pcb')
    await page.locator('[data-id=import-ioc]').click()
    await page.getByRole('button', { name: '写入硬件配置' }).waitFor()
    await page.getByRole('button', { name: '取消', exact: true }).click()
    await go('debug')
    await page.getByRole('button', { name: '烧录预演' }).click()
    await page.locator('#console').filter({ hasText: '"dry_run": true' }).waitFor()
    await idle()
    const adapter = page.locator('[data-key=adapter]')
    const serial = page.locator('[data-key=probe]')
    await adapter.selectOption('cmsis-dap')
    await serial.fill('DEMO123')
    await trigger('[data-id=identify-plan]')
    const consoleText = page.locator('#console')
    await consoleText.filter({ hasText: '"writes": false' }).waitFor()
    assert((await consoleText.innerText()).includes('DEMO123'))
    await screenshot('dap')
    await page.getByRole('button', { name: '烧录预演' }).click()
    await consoleText.filter({ hasText: 'interface/cmsis-dap.cfg' }).waitFor()
    await idle()
    await page.locator('[data-key=confirm]').fill('old-board')
    await adapter.selectOption('stlink')
    await page.locator('[data-id=identify-plan]').waitFor({ state: 'detached' })
    assert.equal(await serial.inputValue(), '')
    assert.equal(await page.locator('[data-key=confirm]').inputValue(), '')
    assert(!(await consoleText.innerText()).includes('DEMO123'))
    console.log('PASS protected locks, IOC preview, ST-Link and DAPLink dry runs and serial reset')
    await go('verify')
    await trigger('[data-id=verify]')
    const statusChips = page.locator('[data-id=verification-summary] .tag')
    assert.deepEqual(await statusChips.allTextContents(), ['UNKNOWN'])
    assert.equal(await page.locator('.digest').count(), 0)
    await go('build')
    await trigger('[data-id=build]')
    await page.locator('#console').filter({ hasText: 'firmware.elf' }).waitFor()
    await go('analysis')
    await page.locator('.meter').first().waitFor()
    await screenshot('compiled')
    const layout = page.locator('[data-id=memory-layout]')
    assert.equal(await layout.getAttribute('open'), null)
    await layout.locator('summary').click()
    const lengths = await layout.locator('tbody tr td:nth-child(2)').allTextContents()
    const [hex, elf, bin, data, msp, apps, total] = lengths.map(Number)
    assert(hex > 0 && hex <= elf && elf <= bin && data + msp + apps === total && total > 0)
    assert((await layout.innerText()).includes('段内填充'))
    await screenshot('memory-layout')
    await go('verify')
    await trigger('[data-id=verify]')
    await page
      .getByText(/已复核/)
      .first()
      .waitFor()
    const checkRows = page.locator('[data-id=verification-checks] tbody tr')
    const statusOf = async (id) =>
      checkRows
        .filter({ has: page.getByText(id, { exact: true }) })
        .locator('.tag')
        .innerText()
    assert.deepEqual(await statusChips.allTextContents(), ['PASS', 'UNKNOWN', 'N/A'])
    assert.equal(await statusOf('image'), 'PASS')
    assert.equal(await statusOf('hardware'), 'UNKNOWN')
    assert.equal(await statusOf('protected_policy'), 'N/A')
    await checkRows.filter({ hasText: '按当前配置独立检查 ELF' }).waitFor()
    await screenshot('verified')
    await trigger('[data-id=language]')
    await trigger('[data-id=theme]')
    await page.getByText('Build checks', { exact: true }).first().waitFor()
    assert.equal(await statusOf('hardware'), 'UNKNOWN')
    await checkRows.filter({ hasText: 'Independent ELF' }).waitFor()
    await screenshot('verified-en-dark')
    await trigger('[data-id=language]')
    await trigger('[data-id=theme]')
    for (const damage of ['missing', 'duplicate', 'scope', 'status']) {
      corruptReport = damage
      await trigger('[data-id=report]')
      assert.equal(await page.getByText(/已复核/).count(), 0)
      assert.equal(await statusChips.count(), 0)
      assert.equal(await page.locator('[data-id=impact-reuse]').count(), 0)
      await page.getByText('当前没有可读取的逐项结果。', { exact: false }).waitFor()
    }
    await trigger('[data-id=verify]')
    await page.locator('#issue.error').filter({ hasText: '复核结果与当前映像不匹配' }).waitFor()
    assert.equal(await page.locator('.digest').count(), 0)
    assert.equal(await page.getByText(/已复核/).count(), 0)
    corruptReport = false
    const src = (await command(['editor', project])).data.model.system.apps[0].sources[0]
    const input = path.join(project, src)
    const before = fs.readFileSync(input)
    try {
      fs.appendFileSync(input, '\n/* Test a changed build input */\n')
      await trigger('[data-id=verify]')
      await page.locator('#issue-text').filter({ hasText: 'SS454' }).waitFor()
      assert.deepEqual(await statusChips.allTextContents(), ['FAIL'])
      assert.equal(await page.locator('.digest').count(), 0)
      assert.equal(await page.getByText(/已复核/).count(), 0)
    } finally {
      fs.writeFileSync(input, before)
    }
    await trigger('[data-id=report]')
    assert.equal(await page.getByText(/已复核/).count(), 0)
    assert.equal(await statusOf('image'), 'PASS')
    console.log('PASS four-state results, changed source rejected, manual report clears verification')
    if (process.argv.includes('--review')) {
      assert.deepEqual(errors, [])
      return
    }
    await page.setViewportSize({ width: 650, height: 790 })
    for (const name of screens) {
      await go(name)
      const excess = await page.locator('#workspace').evaluate((el) => el.scrollWidth - el.clientWidth)
      assert(excess < 3, `narrow ${name} overflow ${excess}`)
    }
    await go('hardware')
    await screenshot('narrow')
    await page.getByRole('button', { name: '新建工程' }).click()
    await page.locator('[data-template=minimal]').click()
    await page.locator('[data-key=starterMcu]').selectOption('STM32G474RCT6')
    await page.locator('[data-template=sd_read]').click()
    assert.equal(await page.locator('[data-key=starterMcu]').count(), 0)
    await page.locator('[data-template=minimal]').click()
    assert.equal(await page.locator('[data-key=starterMcu]').inputValue(), '')
    await page.locator('[data-key=starterMcu]').selectOption('STM32F407VET6')
    await page.locator('[data-key=newName]').fill('new_project')
    await trigger('[data-id=create]')
    await page.locator('.board-banner').waitFor()
    assert(fs.existsSync(path.join(workspace, 'new_project', 'hardware.toml')))
    const target = page.locator('[data-key=mcu]')
    assert.equal(await target.inputValue(), 'STM32F407VET6')
    await target.selectOption('STM32F103C8T6')
    await validate()
    await go('pcb')
    const devices = await page.locator('[data-key=newDevice] option').allTextContents()
    for (const dev of ['SPI1', 'USART1', 'ADC1', 'I2C1', 'I2C2']) {
      assert(devices.some((x) => x.includes(dev)))
    }
    await page.locator('[data-key=newDevice]').selectOption('ADC1')
    await page.getByRole('button', { name: '添加实例' }).click()
    await page.locator('[data-key=vrefintEnabled]').check()
    assert((await page.locator('#workspace').innerText()).includes('读取通道 17'))
    await page.locator('.device-card [data-key=enabled]').check()
    await validate()
    await go('build')
    assert.equal(await page.locator('[data-id=test]').count(), 0)
    assert(await page.locator('[data-id=build]').isVisible())
    assert((await page.locator('#workspace').innerText()).includes('QEMU 模型只支持 CPU'))
    await go('pcb')
    await page.locator('.device-card button[title="删除外设"]').click()
    await validate()
    await go('build')
    assert(await page.locator('[data-id=test]').isVisible())
    await go('kernel')
    assert(await page.locator('[data-id=protected]').isDisabled())
    assert(await page.locator('[data-key=mpu]').isDisabled())
    await go('hardware')
    await target.selectOption('STM32G474RET6')
    await go('pcb')
    assert((await page.locator('#workspace option').allTextContents()).some((x) => x.includes('FDCAN1')))
    await go('hardware')
    await target.selectOption('STM32H743ZIT6')
    await page.locator('[data-key=ram_bank]').selectOption('DTCM')
    await page.locator('[data-key=icache]').check()
    await page.locator('[data-key=dcache]').check()
    await validate()
    assert.equal(await page.locator('[data-key=ram_bytes]').inputValue(), '131072')
    assert((await page.locator('#workspace').innerText()).includes('AXI SRAM'))
    await screenshot('banks')
    await page.getByRole('button', { name: '添加试算' }).click()
    await page.locator('[data-key=refresh_window_us]').fill('32000')
    await validate()
    assert((await page.locator('#sdram-summary').textContent()).includes('刷新计数 230'))
    await go('pcb')
    await page.locator('[data-key=newDevice]').selectOption('ADC3')
    await page.getByRole('button', { name: '添加实例' }).click()
    const ref = page.locator('[data-key=vrefintEnabled]')
    assert(await ref.isChecked())
    await page.locator('.device-card [data-key=enabled]').check()
    await validate()
    await ref.uncheck()
    await page.locator('#issue.error').waitFor()
    await ref.check()
    await validate()
    await trigger('[data-id=save]')
    const saved = fs.readFileSync(path.join(workspace, 'new_project', 'hardware.toml'), 'utf8')
    assert(saved.includes('ADC3') && saved.includes('vrefint = 1'), saved)
    console.log('PASS H7 ADC3 internal channel and missing reference rejection')
    await page.locator('[data-key=newDevice]').selectOption('TIM1')
    await page.getByRole('button', { name: '添加实例' }).click()
    const tim = page.locator('.device-card').filter({ hasText: 'TIM1' })
    const internalPwm = tim.locator('[data-key=internalPwm]')
    const ch1 = tim.getByRole('button', { name: /^PA8(?:，|$)/ })
    assert(await internalPwm.isDisabled())
    await tim.locator('[data-key=enabled]').check()
    await ch1.click()
    assert(await internalPwm.isDisabled())
    await ch1.click()
    await internalPwm.check()
    assert(await ch1.isDisabled())
    assert((await ch1.getAttribute('aria-label')).includes('内部比较模式'))
    await tim.locator('details[data-id^=parameters-] > summary').click()
    await tim.locator('[data-key=period_us]').fill('65536')
    await page.locator('#issue.error').waitFor()
    await tim.locator('[data-key=period_us]').fill('60000')
    await validate()
    await trigger('[data-id=save]')
    const savedTimer = fs.readFileSync(path.join(workspace, 'new_project', 'hardware.toml'), 'utf8')
    assert(savedTimer.includes('internal_pwm = 1') && !savedTimer.includes('TIM1_CH1'), savedTimer)
    console.log('PASS internal timer period, save and pin interlock')
    await go('hardware')
    assert(saved.includes('DTCM') && saved.includes('dcache = true'), saved)
    assert(saved.includes('refresh_window_us = 32000'), saved)
    console.log('PASS MCU switching, F103 interlocks, G4 IP, H7 memory selection and cache options')
    await page.getByRole('button', { name: '新建工程' }).click()
    await page.locator('[data-template=sd_read]').click()
    await page.locator('[data-key=newName]').fill('card_sample')
    await trigger('[data-id=create]')
    await page.locator('.board-banner').waitFor()
    await go('pcb')
    const sectors = page.locator('[data-key=readBlocks]')
    assert(await sectors.isChecked())
    assert((await page.locator('#workspace').innerText()).includes('独占扇区范围'))
    await sectors.uncheck()
    await page.locator('#issue.error').waitFor()
    await sectors.check()
    await validate()
    await trigger('[data-id=save]')
    const card = fs.readFileSync(path.join(workspace, 'card_sample', 'hardware.toml'), 'utf8')
    assert(card.includes('read_blocks = 1') && card.includes('SDIO_D0'), card)
    console.log('PASS SD sector mode, wrong grant rejection and saved read-only configuration')
    await page.getByRole('button', { name: '新建工程' }).click()
    await page.locator('[data-template=driver]').click()
    await page.locator('[data-key=newName]').fill('driver_demo')
    await trigger('[data-id=create]')
    await page.locator('.board-banner').waitFor()
    await go('apps')
    await page.getByRole('button', { name: '驱动包', exact: true }).click()
    const packages = page.locator('#workspace')
    assert((await packages.innerText()).includes('Echo_CheckPattern'))
    await trigger('[data-id=driver-preview]')
    await page.locator('#issue.error').waitFor()
    const driverDir = path.join(project, 'drivers')
    assert(fs.statSync(driverDir).isDirectory())
    const pathSource = path.join(driverDir, 'readout.c')
    const oldSys = fs.readFileSync(path.join(project, 'system.toml'), 'utf8')
    const contents = '#include "ss_core.h"\nSsResult Readout_Init(void){return SS_OK;}\n'
    fs.writeFileSync(pathSource, contents)
    fs.writeFileSync(
      path.join(driverDir, 'driver.toml'),
      [
        'format=1',
        'name="readout"',
        'version="1.1.0"',
        'license="MIT"',
        'sources=["readout.c"]',
        'targets=["STM32F407VGT6"]',
        'init="Readout_Init"',
        'conditions=["<b>single owner</b>"]',
        'dependencies={echo="0.1.0"}',
        'requires=[]',
      ].join('\n'),
    )
    await page.locator('[data-key=driverManifest]').fill('drivers/driver.toml')
    await trigger('[data-id=driver-preview]')
    await page.locator('[data-id=driver-stage]').waitFor()
    const planText = await packages.innerText()
    assert(planText.includes('Echo_CheckPattern → Readout_Init'))
    assert(planText.includes('<b>single owner</b>'))
    assert((await packages.evaluate((e) => e.scrollWidth - e.clientWidth)) < 3)
    await screenshot('driver-preview')
    fs.appendFileSync(pathSource, '\n')
    await trigger('[data-id=driver-stage]')
    await page.locator('#issue.error').waitFor()
    assert((await page.locator('#issue-text').textContent()).includes('内容有变化'))
    assert.equal(fs.readFileSync(path.join(project, 'system.toml'), 'utf8'), oldSys)
    await trigger('[data-id=driver-preview]')
    await trigger('[data-id=driver-stage]')
    await validate()
    assert.equal(fs.readFileSync(path.join(project, 'system.toml'), 'utf8'), oldSys)
    await trigger('[data-id=save]')
    const sequence = (await command(['driver', 'list', project])).data.applications[0].initialization
    assert.deepEqual(sequence, ['Echo_CheckPattern', 'Readout_Init'])
    await page.getByRole('button', { name: '线程', exact: true }).click()
    await go('hardware')
    console.log(
      'PASS package preview, escaped conditions, dependency order, stale content rejection and draft save',
    )

    await page.setViewportSize({ width: 1360, height: 860 })
    await ports()
    await busCases()
    for (const mcu of ['STM32G474RCT6', 'STM32G474RET6', 'STM32H743ZIT6']) {
      const name = 'isolated_' + mcu.toLowerCase()
      await page.getByRole('button', { name: '新建工程' }).click()
      await page.locator('[data-template=minimal]').click()
      await page.locator('[data-key=newName]').fill(name)
      await trigger('[data-id=create]')
      await page.locator('.board-banner').waitFor()
      await target.selectOption(mcu)
      await validate()
      await go('kernel')
      assert(await page.locator('[data-id=protected]').isEnabled())
      await trigger('[data-id=protected]')
      await validate()
      assert(await page.locator('[data-key=mpu]').isDisabled())
      await trigger('[data-id=save]')
      assert.equal((await command(['port', 'check', project])).data.profile.mcu, mcu)
      const sys = fs.readFileSync(path.join(project, 'system.toml'), 'utf8')
      assert(sys.includes('mode = "Protected"') && sys.includes('mpu = true'))
      assert.equal(await page.locator('#topbar .tag').textContent(), 'Protected')
      await trigger('[data-id=quick-build]')
      assert.equal(
        await page.locator('#issue.error').count(),
        0,
        await page.locator('#issue-text').textContent(),
      )
      assert(fs.existsSync(path.join(project, '.ss', 'build', 'firmware.elf')))
      await go('verify')
      await trigger('[data-id=verify]')
      assert.equal(
        await page.locator('#issue.error').count(),
        0,
        await page.locator('#issue-text').textContent(),
      )
      assert.equal(await statusChips.first().innerText(), 'PASS')
      for (const key of ['image', 'partitions', 'protected_policy', 'impact', 'lean'])
        assert.equal(await statusOf(key), 'PASS')
      assert.equal(await statusOf('hardware'), 'UNKNOWN')
      await page
        .getByText(/已复核/)
        .first()
        .waitFor()
      await go('debug')
      await page.getByRole('button', { name: '烧录预演' }).click()
      await page.locator('#console').filter({ hasText: '"dry_run": true' }).waitFor()
      console.log('PASS', mcu, 'Protected defaults, CLI build, checked artifact and dry run')
    }
    if (!cortexOnly) {
      await page.getByRole('button', { name: '新建工程' }).click()
      await page.locator('[data-template=amp]').click()
      await page.locator('[data-key=newName]').fill('amp_pair')
      await trigger('[data-id=create]')
      await page.locator('.board-banner').waitFor()
      await validate()
      assert((await page.locator('#workspace').innerText()).includes('CLINT'))
      await go('apps')
      assert(await page.locator('[data-key=cpu]').first().isEnabled())
      await go('build')
      assert.equal(await page.locator('[data-id=build]').count(), 0)
      await trigger('[data-id=test]')
      await page.getByText('实验目标', { exact: true }).first().waitFor()
      assert(fs.existsSync(path.join(workspace, 'amp_pair', '.ss', 'simulation', 'firmware.elf')))
      await go('analysis')
      await screenshot('amp')
      console.log('PASS dual CPU template, static CPU assignment and live RV32 simulation')
      for (const [template, label] of [
        ['esp32c3', 'ESP32-C3'],
        ['esp32s3', 'ESP32-S3'],
      ]) {
        await page.getByRole('button', { name: '新建工程' }).click()
        await page.locator(`[data-template=${template}]`).click()
        await page.locator('[data-key=newName]').fill(template + '_sample')
        await trigger('[data-id=create]')
        await page.locator('.board-banner').waitFor()
        await validate()
        assert((await page.locator('#workspace').innerText()).includes('指令 IRAM'))
        await go('pcb')
        assert.equal(await page.getByRole('button', { name: '导入 IOC' }).count(), 0)
        await go('kernel')
        assert(await page.locator('[data-key=tickless]').isDisabled())
        assert(await page.locator('[data-id=protected]').isDisabled())
        await go('build')
        assert(await page.locator('[data-key=lean]').isDisabled())
        await trigger('[data-id=doctor]')
        assert((await page.locator('#workspace').innerText()).includes('Espressif QEMU'))
        await go('debug')
        assert.equal(await page.locator('[data-key=probe]').count(), 0)
        await trigger('[data-id=test]')
        await page.locator('#simulation-log').waitFor()
        const logs = await page.locator('#simulation-log').textContent()
        assert(logs.includes(label + ' (ram boot)') && logs.includes(label + ' (rom boot)'), logs)
        await go('analysis')
        await page.getByText('双段装载', { exact: true }).waitFor()
        if (template === 'esp32s3') {
          await page.getByText('静态分核', { exact: true }).waitFor()
          await screenshot('s3')
        }
        console.log('PASS', template, 'template, supported tools, live QEMU boots and IRAM/DRAM report')
      }
    }
    await page.getByRole('button', { name: '新建工程' }).click()
    await page.locator('[data-template=m33]').click()
    await page.locator('[data-key=newName]').fill('cpu_reference')
    await trigger('[data-id=create]')
    await page.locator('.board-banner').waitFor()
    await validate()
    assert((await page.locator('#workspace').innerText()).includes('mps2-an505'))
    assert.equal(await page.locator('.chip-silhouette svg').count(), 0)
    await go('pcb')
    assert.equal(await page.getByRole('button', { name: '导入 IOC' }).count(), 0)
    await go('debug')
    assert.equal(await page.locator('[data-key=probe]').count(), 0)
    await trigger('[data-id=test]')
    await page.locator('#simulation-log').filter({ hasText: 'RESULT 0 FAULTS 0' }).waitFor()
    console.log('PASS M33 simulation, no physical controls')

    await page.getByRole('button', { name: '新建工程' }).click()
    await page.locator('[data-template=frames]').click()
    await page.locator('[data-key=newName]').fill('transfer')
    await trigger('[data-id=create]')
    await page.locator('.board-banner').waitFor()
    await go('apps')
    await page.getByRole('button', { name: 'IPC', exact: true }).click()
    const firstSet = page
      .locator('.inner-card')
      .filter({ has: page.locator('.checks') })
      .first()
    const selected = firstSet.getByRole('checkbox', { name: 'flags', exact: true })
    assert(await selected.isChecked())
    await selected.uncheck()
    assert.equal(await firstSet.getByText('位 4 · flags').count(), 0)
    await selected.check()
    await firstSet.getByText('位 4 · flags').waitFor()
    const queuePolicy = page.locator('[data-key=overflow]').first()
    await queuePolicy.selectOption('drop_oldest')
    await validate()
    await trigger('[data-id=save]')
    assert(fs.readFileSync(path.join(project, 'system.toml'), 'utf8').includes('drop_oldest'))
    await go('build')
    await trigger('[data-id=test]')
    await page.getByText('最近一次仿真记录', { exact: true }).click()
    await page
      .locator('details[open] pre')
      .filter({ hasText: /^PASS SSRTOS transfer[\s\S]*RESULT 0 FAULTS 0/ })
      .waitFor()
    await go('analysis')
    await page.getByText('等待集成员总数', { exact: true }).waitFor()
    const tableRow = page
      .locator('table')
      .filter({ hasText: '等待集成员总数' })
      .locator('tbody tr')
      .first()
    assert((await tableRow.innerText()).includes('40 B'))
    const columns = await page
      .locator('table')
      .filter({ hasText: '等待集成员总数' })
      .locator('th')
      .allTextContents()
    const waitingColumn = columns.indexOf('等待集成员总数')
    assert(waitingColumn >= 0)
    assert.equal(await tableRow.locator('td').nth(waitingColumn).innerText(), '7')
    console.log('PASS byte rings, wait set bit order, queue policy and IPC resources')

    await page.getByRole('button', { name: '新建工程' }).click()
    await page.locator('[data-template=blocks]').click()
    await page.locator('[data-key=newName]').fill('private_blocks')
    await trigger('[data-id=create]')
    await page.locator('.board-banner').waitFor()
    await go('apps')
    await page.getByRole('button', { name: 'IPC', exact: true }).click()
    const unit = page.locator('[data-key=block_bytes]').first()
    assert.equal(await unit.inputValue(), '64')
    assert(await page.getByRole('checkbox', { name: 'samples', exact: true }).isChecked())
    await unit.fill('6')
    await page.locator('#issue-text').filter({ hasText: 'SS322' }).waitFor()
    await unit.fill('64')
    await validate()
    await trigger('[data-id=save]')
    await go('build')
    await trigger('[data-id=test]')
    assert.equal(await page.locator('#issue.error').count(), 0, await page.locator('#issue-text').innerText())
    await go('analysis')
    const reserved = page.locator('table').filter({ hasText: '私有块池' })
    // Wait for this project's simulation report before checking the actual allocation.
    await reserved.getByText('exchange', { exact: true }).waitFor({timeout: 20000})
    assert.equal(await reserved.getByText('208 B', { exact: true }).count(), 1)
    assert((await reserved.innerText()).toLowerCase().includes('0x2001e000'))
    await screenshot('blocks')
    console.log('PASS block size repair, pool readiness and private RAM reservation')

    await page.getByRole('button', { name: '新建工程' }).click()
    await page.locator('[data-template=events]').click()
    await page.locator('[data-key=newName]').fill('joining')
    await trigger('[data-id=create]')
    await page.locator('.board-banner').waitFor()
    await go('apps')
    await page.getByRole('button', { name: 'IPC', exact: true }).click()
    const mask = page.locator('[data-key=mask]').first()
    const eventTarget = page.getByRole('combobox', { name: '目标事件' }).first()
    assert.equal(await mask.inputValue(), '0x80000000')
    assert.equal(await page.getByRole('combobox', { name: '目标事件' }).count(), 7)
    await eventTarget.selectOption('pair')
    await page.locator('#issue-text').filter({ hasText: 'SS322' }).waitFor()
    await eventTarget.selectOption('audit')
    await validate()
    await mask.fill('0')
    await page.locator('#issue-text').filter({ hasText: 'SS322' }).waitFor()
    await mask.fill('0x80000000')
    await validate()
    await trigger('[data-id=save]')
    await screenshot('events')
    await go('build')
    await trigger('[data-id=test]')
    await go('analysis')
    const chain = page.locator('table').filter({ hasText: '最长路径' })
    await chain.getByText('7', { exact: true }).waitFor()
    await chain.getByText('4', { exact: true }).waitFor()
    console.log('PASS seven static event links, cycle repair, high-bit mask and four-hop path')

    await page.getByRole('button', { name: '新建工程' }).click()
    await page.locator('[data-template=observer]').click()
    await page.locator('[data-key=newName]').fill('inspection')
    await trigger('[data-id=create]')
    await page.locator('.board-banner').waitFor()
    await validate()
    await go('services')
    assert(await page.locator('[data-key=debug_snapshot]').isChecked())
    await go('debug')
    await adapter.selectOption('cmsis-dap')
    await page.locator('[data-id=inspect-plan]').waitFor()
    await go('build')
    await trigger('[data-id=test]')
    assert.equal(
      await page.locator('#issue.error').count(),
      0,
      await page.locator('#issue-text').textContent(),
    )
    await go('debug')
    const inspection = page.locator('[data-id=inspection-threads]')
    const faultList = page.locator('[data-id=inspection-faults]')
    await inspection.filter({ hasText: 'Observer_Run' }).waitFor()
    assert.equal(await inspection.locator('tbody tr').count(), 4)
    assert.equal(await faultList.locator('tbody tr').count(), 4)
    assert((await faultList.innerText()).includes('Load_Run'))
    assert(!(await faultList.innerText()).includes('Aux_Run'))
    await inspection.scrollIntoViewIfNeeded()
    await screenshot('inspection')
    await page.setViewportSize({ width: 610, height: 820 })
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth))
    await page.setViewportSize({ width: 1360, height: 860 })
    await go('services')
    await page.locator('[data-key=debug_snapshot]').uncheck()
    await validate()
    await go('debug')
    assert.equal(await page.locator('[data-id=inspect-live]').count(), 0)
    assert.equal(await inspection.count(), 0)
    await trigger('[data-id=save]')
    console.log(
      'PASS SSD1 dashboard, four threads, filtered faults, narrow layout and disabling clears evidence',
    )

    await page.getByRole('button', { name: '新建工程' }).click()
    await page.locator('[data-template=partition]').click()
    await page.locator('[data-key=newName]').fill('timeline')
    await trigger('[data-id=create]')
    await page.locator('.board-banner').waitFor()
    await validate()
    await go('kernel')
    const traceMode = page.locator('[data-key=traceMode]')
    assert.equal(await traceMode.inputValue(), 'schedule_trace')
    await traceMode.selectOption('off')
    await validate()
    assert(await traceMode.isVisible(), 'keep the sampling menu open when turning tracing off')
    await traceMode.selectOption('cycle_trace')
    await validate()
    await traceMode.selectOption('schedule_trace')
    await validate()
    await trigger('[data-id=save]')
    await go('build')
    await trigger('[data-id=test]')
    assert.equal(
      await page.locator('#issue.error').count(),
      0,
      await page.locator('#issue-text').textContent(),
    )
    await go('verify')
    const stats = page.locator('[data-id=trace-summary]')
    await stats.filter({ hasText: '1024 / 1024' }).waitFor()
    assert((await stats.innerText()).includes('512'))
    assert((await stats.innerText()).includes('384'))
    const cell = (n) => page.locator('[data-step="' + n + '"]')
    const detail = page.locator('[data-id=trace-detail]')
    assert.equal(await page.locator('[data-step]').count(), 32)
    await cell(2).click()
    assert((await detail.innerText()).includes('High_Run'))
    assert((await detail.innerText()).includes('Low_Run'))
    assert.equal(await cell(2).getAttribute('aria-pressed'), 'true')
    await stats.scrollIntoViewIfNeeded()
    await screenshot('dispatch')
    await cell(3).click()
    assert((await detail.innerText()).includes('应用'))
    assert((await detail.innerText()).includes('空闲'))
    await cell(8).click()
    for (const name of ['High_Run', 'Low_Run', 'Other_Run']) {
      assert((await detail.locator('dd').last().innerText()).includes(name))
    }
    await trigger('[data-id=trace-next]')
    await cell(33).waitFor()
    await trigger('[data-id=trace-last]')
    await cell(1024).waitFor()
    assert((await detail.innerText()).includes('Other_Run'))
    assert((await detail.innerText()).includes('High_Run'))
    await trigger('[data-id=trace-previous]')
    await cell(961).waitFor()
    await trigger('[data-id=trace-first]')
    await cell(4).click()
    assert((await detail.innerText()).includes('未计费'))
    await page.setViewportSize({ width: 460, height: 800 })
    assert(
      (await page.locator('[data-id=trace-strip]').evaluate((el) => el.scrollWidth - el.clientWidth)) <
        3,
    )
    await page.setViewportSize({ width: 1360, height: 860 })
    console.log('PASS SSP1 trace options, 1024-tick paging, named selections and narrow view')
    await page.getByRole('button', { name: '新建工程' }).click()
    await page.locator('[data-template=realtime]').click()
    await page.locator('[data-key=newName]').fill('periodic')
    await trigger('[data-id=create]')
    await page.locator('.board-banner').waitFor()
    await validate()
    await go('kernel')
    await page.locator('[data-id=kernel-tracing] summary').click()
    await traceMode.selectOption('job_trace')
    await validate()
    assert((await page.locator('#workspace').innerText()).includes('2,848 B'))
    assert.equal(await traceMode.inputValue(), 'job_trace')
    await traceMode.selectOption('off')
    await validate()
    assert.equal(await page.locator('[data-key=stop_limit_ns]').inputValue(), '4000000')
    await page.locator('[data-key=stop_limit_ns]').fill('4100000')
    await validate()
    await trigger('[data-id=save]')
    assert(
      fs.readFileSync(path.join(project, 'system.toml'), 'utf8').includes('stop_limit_ns = 4100000'),
    )
    await go('verify')
    const timingCommands = ['realtime', 'realtime-check']
    if (!cortexOnly) timingCommands.push('realtime-matrix', 'realtime-matrix-check')
    for (const command of timingCommands) {
      await trigger('[data-id=' + command + ']')
      await page.locator('[data-id=stop-summary]').filter({ hasText: '3673267 ns' }).waitFor()
      assert.equal(await page.locator('#issue.error').count(), 0)
      assert((await page.locator('#workspace').innerText()).includes('2 / 2 条时限'))
      const n = command.includes('matrix') ? 16 : 0
      assert.equal(await page.locator('[data-id=architecture-table] tbody tr').count(), n)
      assert((await page.locator('#workspace').evaluate((el) => el.scrollWidth - el.clientWidth)) < 3)
    }
    await page.locator('[data-id=stop-summary]').scrollIntoViewIfNeeded()
    await screenshot('realtime')
    await go('build')
    await trigger('[data-id=build]')
    await go('verify')
    const stackTable = page.locator('table').filter({ hasText: '用户栈上限' })
    await stackTable.getByText('208 B', { exact: true }).first().waitFor()
    assert.equal(await stackTable.locator('tbody tr').count(), 2)
    assert((await stackTable.innerText()).includes('Sample_Run'))
    assert((await stackTable.innerText()).includes('Adjust_Run'))
    const readyCost = page.locator('table').filter({ hasText: 'SS.cfgReadyCost' })
    assert.deepEqual(await readyCost.locator('tbody td').allTextContents(), [
      '2',
      '2',
      '2',
      'SS.cfgReadyCost',
    ])
    await stackTable.scrollIntoViewIfNeeded()
    await screenshot('context')
    console.log('PASS per-thread exception allowance and conditional user stack bounds')
    const archive = path.join(project, '.ss', 'realtime', 'report.json')
    const original = fs.readFileSync(archive, 'utf8')
    fs.writeFileSync(archive, JSON.stringify({ ...JSON.parse(original), deadline_certificates: 64 }))
    await trigger('[data-id=realtime-check]')
    await page.locator('#issue.error').waitFor()
    assert.equal(await page.locator('[data-id=stop-summary]').count(), 0)
    await page.getByText('实时性检查失败，已隐藏停止延迟结果。', { exact: false }).waitFor()
    assert.equal(await stackTable.locator('tbody tr').count(), 2)
    fs.writeFileSync(archive, original)
    await trigger('[data-id=realtime-check]')
    await page.locator('[data-id=stop-summary]').waitFor()
    await go('kernel')
    await trigger('[data-id=latency-remove]')
    await validate()
    await trigger('[data-id=save]')
    assert(!fs.readFileSync(path.join(project, 'system.toml'), 'utf8').includes('stop_limit_ns'))
    checkReportOrder = true
    await go('verify')
    assert.equal(await page.locator('[data-id=stop-summary]').count(), 0)
    await trigger('[data-id=realtime]')
    assert.equal(overlap, false, 'timing operation raced an outstanding report request')
    assert.equal(
      await page.locator('#issue.error').count(),
      0,
      await page.locator('#issue-text').textContent(),
    )
    await page.getByText('尚未证明', { exact: true }).first().waitFor()
    await go('kernel')
    await trigger('[data-id=latency-add]')
    await page.locator('#issue.error').waitFor()
    assert.equal(await page.locator('[data-key=min_cpu_hz]').inputValue(), '0')
    console.log(
      'PASS conditional, unknown and stale timing, missing inputs',
      cortexOnly ? '(Cortex-M)' : '(16 architecture assumptions)',
    )
    assert.deepEqual(errors, [])
    console.log(
      'PASS build, analysis, independent verification, narrow panel layout and project creation',
    )
  } finally {
    await browser.close()
  }
}
main()
  .catch((e) => {
    console.error(e)
    process.exitCode = 1
  })
  .finally(() => {
    const folder = fs.realpathSync(workspace)
    if (
      path.dirname(folder) === fs.realpathSync(process.env.TEMP) &&
      path.basename(folder).startsWith('ss-editor-')
    )
      fs.rmSync(folder, { recursive: true, force: true })
  })
