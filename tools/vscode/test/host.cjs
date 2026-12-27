/* Invoked by VS Code's extension test host against the installed VSIX. */
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vscode = require('vscode')
const root = process.env.SSRTOS_EXTENSION_TEST
const log = (value) => fs.appendFileSync(path.join(root, 'checks.log'), value + '\n')
const waitFor = async (condition, description, ms = 25000) => {
  const deadline = Date.now() + ms
  while (Date.now() < deadline) {
    if (await condition()) return
    await new Promise((done) => setTimeout(done, 150))
  }
  throw new Error('Timed out: ' + description)
}
const hoverText = (h) => h.contents.map((c) => (typeof c === 'string' ? c : c.value)).join(' ')
async function suite() {
  assert(root && fs.existsSync(root))
  log('VS Code ' + vscode.version + ' trust=' + vscode.workspace.isTrusted)
  const limited = process.env.SSRTOS_CHECK_RESTRICTED === '1'
  assert.equal(vscode.workspace.isTrusted, !limited)
  const ext = vscode.extensions.getExtension('ssrtos.ssrtos')
  assert(ext, 'extension not discovered')
  log('location ' + ext.extensionPath)
  const api = await ext.activate()
  const dir = vscode.workspace.workspaceFolders[0].uri.fsPath
  const file = (name) => vscode.Uri.file(path.join(dir, name))
  const all = await api.discover()
  assert.equal(all.length, 1)
  const commands = await vscode.commands.getCommands(true)
  const expected = ext.packageJSON.contributes.commands.map((o) => o.command)
  assert(expected.every((name) => commands.includes(name)))
  log('PASS project recognition and ' + expected.length + ' commands')
  const doc = await vscode.workspace.openTextDocument(file('system.toml'))
  const editor = await vscode.window.showTextDocument(doc)
  assert(['ssrtos-toml', 'toml'].includes(doc.languageId), doc.languageId)
  const call = async (action) => {
    const value = await vscode.commands.executeCommand('ssrtos.' + action, doc.uri)
    assert(value?.ok !== false, JSON.stringify(value))
    return value
  }
  if (limited) {
    const response = await vscode.commands.executeCommand('ssrtos.doctor')
    assert.equal(response.ok, false)
    assert.equal(response.code, 'SS820')
    const hover = await vscode.commands.executeCommand(
      'vscode.executeHoverProvider',
      doc.uri,
      doc.positionAt(doc.getText().indexOf('priority') + 2),
    )
    log('priority hover ' + hover.map(hoverText).join(' '))
    assert(
      hover.some((h) => hoverText(h).includes('调度优先级') && hoverText(h).includes('31')),
      JSON.stringify(hover),
    )
    assert.equal(api.views().length, 0)
    log('PASS restricted mode keeps documentation available and refuses CLI')
    fs.writeFileSync(
      path.join(root, 'restricted-pass.json'),
      JSON.stringify({ version: vscode.version, restricted: true }),
    )
    return
  }
  const toolchain = await call('doctor')
  assert(toolchain.standard_ready)
  assert.equal((await call('validate')).system.mode, 'Standard')
  const completion = await vscode.commands.executeCommand(
    'vscode.executeCompletionItemProvider',
    doc.uri,
    doc.positionAt(doc.getText().indexOf('mode =')),
  )
  assert(completion.items.some((item) => item.label === 'mode'))
  const hintsFolder = path.join(root, 'port-hints')
  fs.mkdirSync(hintsFolder, { recursive: true })
  const portFile = vscode.Uri.file(path.join(hintsFolder, 'system.toml'))
  fs.writeFileSync(
    portFile.fsPath,
    '[[apps.ports]]\nmessage_bytes = 64\nschema_version = 1\n[kernel]\nbudget_trace = true\n',
  )
  const portDoc = await vscode.workspace.openTextDocument(portFile)
  const portFields = await vscode.commands.executeCommand(
    'vscode.executeCompletionItemProvider',
    portDoc.uri,
    new vscode.Position(1, 0),
  )
  for (const key of ['data_type', 'message_bytes', 'schema_version'])
    assert(
      portFields.items.some((item) => item.label === key),
      key,
    )
  assert((await docsAt(portDoc, 'message_bytes')).includes('1024'))
  assert((await docsAt(portDoc, 'schema_version')).includes('65535'))
  const kernelFields = await vscode.commands.executeCommand(
    'vscode.executeCompletionItemProvider',
    portDoc.uri,
    new vscode.Position(4, 0),
  )
  assert(kernelFields.items.some((item) => item.label === 'budget_trace'))
  assert((await docsAt(portDoc, 'budget_trace')).includes('SS512'))
  log('PASS fixed-size port and physical budget trace completions and hover')
  const manifestFile = file('driver.toml')
  fs.writeFileSync(manifestFile.fsPath, 'format = 1\n[[requires]]\ninterface = "spi"\n')
  const manifest = await vscode.workspace.openTextDocument(manifestFile)
  const manifestOptions = await vscode.commands.executeCommand(
    'vscode.executeCompletionItemProvider',
    manifest.uri,
    manifest.positionAt(manifest.getText().indexOf('spi') + 3),
  )
  assert(manifestOptions.items.some((item) => item.label === 'spi_transfer_word'))
  const interfaces = await vscode.commands.executeCommand(
    'vscode.executeCompletionItemProvider',
    manifest.uri,
    manifest.positionAt(manifest.getText().indexOf('spi')),
  )
  for (const key of ['spi_start', 'i2c_start', 'uart_read_try'])
    assert(
      interfaces.items.some((item) => item.label === key),
      key,
    )
  const manifestDocs = await vscode.commands.executeCommand(
    'vscode.executeHoverProvider',
    manifest.uri,
    new vscode.Position(2, 1),
  )
  const documentation = manifestDocs.map(hoverText).join(' ').replaceAll('\\_', '_')
  assert(
    documentation.includes('ss_driver_') && documentation.includes('spi_transfer_word'),
    documentation,
  )
  assert.equal((await api.discover()).length, 1)
  log('PASS optional driver.toml interface completion and hover')
  const hints = await vscode.commands.executeCommand(
    'vscode.executeHoverProvider',
    doc.uri,
    doc.positionAt(doc.getText().indexOf('tick_hz') + 2),
  )
  assert(hints.some((h) => hoverText(h).includes('CPU')))
  const source = await vscode.workspace.openTextDocument(file('blink.c'))
  const functions = await vscode.commands.executeCommand(
    'vscode.executeHoverProvider',
    source.uri,
    source.positionAt(source.getText().indexOf('ss_kernel_time_sleep') + 4),
  )
  assert(functions.some((h) => hoverText(h).includes('SsResult ss_kernel_time_sleep')))
  fs.writeFileSync(
    file('sample.rs').fsPath,
    [
      'fn read_sample() { let _ = ss::app::read(1); }',
      'fn timer() { let _ = HANDLE_TIM1.timer_run(true); }',
      'fn message() { let _ = ss::comm::Block::acquire(0); }',
      'fn serial() { let _ = HANDLE_USART2.send_byte(1); }',
      'fn stepped() { let _ = HANDLE_SPI1.spi_start; let _ = HANDLE_I2C2.i2c_start; }',
      'fn payload() { let _ = ss::driver::DriverPacket::bytes; }',
      'fn unknown() { let _ = HANDLE_MISSING.timer_run(false); }',
      'fn heap() { let _ = ss::dynamic::Allocation::allocate(4); }',
      'fn grant() { let _ = HANDLE_USART2.check(1, 0, 0); }',
      'fn inspect() { let _ = ss::driver::Device::timer_query; }',
      'fn storage() { let _ = ss::storage::Client::cancel_try; let _ = ss::storage::advance_media_try; }',
      'fn clock() { let _ = ss::app::Sample::timestamp; }',
      'fn meter() { let _ = ss::meter; }',
      'fn sent() { let _ = ss::app::RecordInfo::timestamp; }',
      'fn record() { let _ = ss::app::write_bytes; let _ = ss::app::read_bytes; }',
    ].join('\n'),
  )
  const rust = await vscode.workspace.openTextDocument(file('sample.rs'))
  const rustHover = await vscode.commands.executeCommand(
    'vscode.executeHoverProvider',
    rust.uri,
    rust.positionAt(rust.getText().indexOf('ss::app::read') + 10),
  )
  assert(
    rustHover.some((h) => hoverText(h).includes('pub fn read(port: u16)')),
    JSON.stringify(rustHover),
  )
  async function docsAt(text, needle, offset = 1) {
    const i = text.getText().indexOf(needle)
    assert(i >= 0, needle)
    const hover = await vscode.commands.executeCommand(
      'vscode.executeHoverProvider',
      text.uri,
      text.positionAt(i + offset),
    )
    return hover
      .map(hoverText)
      .join(' ')
      .replaceAll('\\_', '_')
      .replaceAll('&nbsp;', ' ')
      .replaceAll('\u00a0', ' ')
  }
  assert(
    (await docsAt(rust, 'ss::storage::Client::cancel_try', 15)).includes(
      'ss_service_storage_cancel_try',
    ),
  )
  assert(
    (await docsAt(rust, 'ss::storage::advance_media_try', 15)).includes(
      'ss_service_store_advance_try',
    ),
  )
  assert((await docsAt(rust, 'ss::app::write_bytes', 11)).includes('ss_app_port_write_bytes'))
  assert((await docsAt(rust, 'ss::app::read_bytes', 11)).includes('ss_app_port_read_bytes_try'))
  const timerDoc = await docsAt(rust, 'HANDLE_TIM1.timer_run', 16)
  assert(
    timerDoc.includes('pub fn timer_run') &&
      timerDoc.includes('独占') &&
      timerDoc.includes('manage'),
    timerDoc,
  )
  const blockDoc = await docsAt(rust, 'ss::comm::Block::acquire', 19)
  assert(blockDoc.includes('ss_comm_pool_acquire_try') && blockDoc.includes('EXHAUSTED'), blockDoc)
  const heapDoc = await docsAt(rust, 'ss::dynamic::Allocation::allocate', 26)
  assert(heapDoc.includes('ss_app_heap_allocate'), heapDoc)
  const grantDoc = await docsAt(rust, 'HANDLE_USART2.check', 16)
  assert(grantDoc.includes('ss_driver_device_check'), grantDoc)
  const meterDoc = await docsAt(rust, 'ss::meter', 5)
  assert(meterDoc.includes('ss_kernel_thread_meter') && meterDoc.includes('Protected'), meterDoc)
  assert((await docsAt(rust, 'ss::app::Sample::timestamp')).includes('64'))
  assert((await docsAt(rust, 'ss::app::RecordInfo::timestamp')).includes('64'))
  assert(!(await docsAt(rust, 'HANDLE_MISSING.timer_run', 18)).includes('pub fn timer_run'))
  async function suggestions(prefix) {
    const start = rust.getText().indexOf(prefix)
    assert(start >= 0, prefix)
    const batch = await vscode.commands.executeCommand(
      'vscode.executeCompletionItemProvider',
      rust.uri,
      rust.positionAt(start + prefix.length),
    )
    return batch.items.filter((i) => i.detail?.startsWith('pub fn '))
  }
  assert((await docsAt(rust, 'ss::driver::DriverPacket::bytes')).includes('64'))
  for (const [name, wanted, excluded] of [
    ['SPI1', 'spi_start', 'i2c_start'],
    ['I2C2', 'i2c_start', 'spi_start'],
  ]) {
    const names = (await suggestions('HANDLE_' + name + '.')).map((x) => x.label)
    assert(
      [wanted, 'bus_cancel', 'bus_poll_try'].every((value) => names.includes(value)),
      JSON.stringify(names),
    )
    assert(!names.includes(excluded) && !names.includes('uart_read_try'), JSON.stringify(names))
  }
  const methods = await suggestions('HANDLE_TIM1.timer_')
  const runItem = methods.find((i) => i.label === 'timer_run')
  assert(runItem && runItem.detail.includes('running: bool'), JSON.stringify(methods))
  assert.equal(rust.getText(runItem.range.replacing ?? runItem.range), 'timer_')
  const serial = await suggestions('HANDLE_USART2.')
  assert(
    ['send_byte', 'transmit_async', 'uart_read_try', 'bus_poll_try', 'bus_cancel', 'check'].every(
      (name) => serial.some((i) => i.label === name),
    ) &&
      !serial.some(
        (i) =>
          i.label.startsWith('timer') ||
          i.label.startsWith('spi_') ||
          i.label.startsWith('i2c_'),
      ),
    JSON.stringify(serial),
  )
  assert(
    (await suggestions('ss::driver::Device::timer_')).some(
      (i) => i.label === 'ss::driver::Device::timer_query',
    ),
  )
  fs.writeFileSync(
    file('drivers.c').fsPath,
    'ss_driver_i2c_write(d, addr, reg, value);\nss_service_fs_read(x);\n' +
      'ss_driver_media_try(d, op, a, p);\nss_service_store_buffer();\n' +
      'ss_service_storage_collect_try(c, r);\nss_service_diagnostics_submit_try(l, p, 1, d, n);',
  )
  const drivers = await vscode.workspace.openTextDocument(file('drivers.c'))
  const i2c = await docsAt(drivers, 'ss_driver_i2c_write')
  assert(i2c.includes('7 位') && i2c.includes('有界同步'), i2c)
  assert((await docsAt(drivers, 'ss_service_fs_read')).includes('只读'))
  const storage = await docsAt(drivers, 'ss_service_storage_collect_try')
  assert(storage.includes('SsStorageResult') && storage.includes('STALE'), storage)
  for (const name of ['ss_driver_media_try', 'ss_service_store_buffer']) {
    const help = await docsAt(drivers, name)
    assert(help.includes('仅 C 直接入口'), help)
  }
  const diagnostics = await docsAt(drivers, 'ss_service_diagnostics_submit_try')
  assert(diagnostics.includes('dropped_full') && diagnostics.includes('48'), diagnostics)
  log('PASS optional storage and diagnostic C service contracts')
  log(
    'PASS generated handle completions, method replacement range, C service, Rust block and device hovers',
  )
  log('PASS toolchain, CLI validation, syntax, schema completions, field and C/Rust API hovers')
  await vscode.window.showTextDocument(doc)
  const offset = doc.getText().indexOf('priority = 8') + 'priority = '.length
  assert(offset > 14)
  const start = doc.positionAt(offset)
  const change = async (n, text) => {
    const e = new vscode.WorkspaceEdit()
    e.replace(doc.uri, new vscode.Range(start, doc.positionAt(offset + n)), text)
    assert(await vscode.workspace.applyEdit(e))
  }
  await change(1, '45')
  const issues = () => vscode.languages.getDiagnostics(doc.uri).filter((d) => d.source === 'SSRTOS')
  await waitFor(() => issues().some((d) => d.code === 'SS312'), 'priority diagnostic')
  assert(issues()[0].range.start.isEqual(start), JSON.stringify(issues()[0].range))
  await change(2, '9')
  await waitFor(() => !issues().length, 'valid unsaved configuration')
  assert(await doc.save())
  log('PASS live unsaved diagnostic and repair at exact column')
  await call('open')
  await waitFor(
    () => api.views().some((v) => v.page === 'structure' && v.ready),
    'project map webview',
  )
  await call('drivers')
  await waitFor(
    () => api.views().some((v) => v.page === 'drivers' && v.ready),
    'drivers and access webview',
  )
  await call('connections')
  await waitFor(
    () => api.views().some((v) => v.page === 'connections' && v.ready),
    'connections webview',
  )
  log('PASS editor webview and connection view')
  assert((await call('generate')).output)
  assert((await call('build')).image === 'IMAGE_CONSISTENT')
  const proof = await call('verify')
  assert(proof.image === 'IMAGE_CONSISTENT')
  assert.equal(proof.mode, 'Standard')
  assert.equal(proof.verification.status, 'PASS')
  assert.equal(proof.verification.scopes.platform, 'UNKNOWN')
  await waitFor(
    () =>
      api
        .views()
        .some(
          (v) =>
            v.page === 'verify' &&
            v.ready &&
            v.verified === proof.elf_sha256 &&
            v.checkStatus === proof.verification.status &&
            v.image === proof.elf_sha256,
        ),
    'matched verification and report in webview',
  )
  const timing = await call('realtime')
  assert.equal(timing.deadline_status, 'unknown')
  assert.equal(timing.latency.status, 'unknown')
  assert(timing.theorems > 0)
  assert.equal(timing.hardware_time_status, 'UNKNOWN')
  assert.equal(timing.implementation_status, 'UNKNOWN')
  assert.deepEqual(await call('realtime-check'), timing)
  await waitFor(
    () => api.views().some((v) => v.page === 'verify' && v.ready && v.realtime === timing.theorems),
    'realtime replay',
  )
  log('PASS unknown timing shown after replay')
  assert((await call('analyze')).image_current)
  await waitFor(() => api.views().some((v) => v.page === 'analysis' && v.ready), 'analysis page')
  assert((await call('impact')).review)
  assert((await call('report')).image.elf_sha256)
  fs.appendFileSync(source.uri.fsPath, '\n/* Intentional source change */\n')
  assert(!(await call('analyze')).image_current)
  await waitFor(
    () => api.views().some((v) => v.page === 'analysis' && v.ready && !v.image && !v.verified),
    'stale report invalidated',
  )
  const revised = await call('impact')
  await waitFor(
    () =>
      api
        .views()
        .some(
          (v) =>
            v.page === 'verify' &&
            v.ready &&
            v.review === revised.review &&
            !v.verified &&
            !v.image,
        ),
    'impact without stale report',
  )
  log(
    'PASS generate, build, matched verification, analysis, impact, report and stale source invalidation',
  )
  for (const action of ['flash', 'debug', 'monitor']) assert((await call(action)).dry_run)
  await waitFor(() => api.views().some((v) => v.page === 'debug' && v.ready), 'debug page')
  const identity = await call('identify')
  assert(identity.dry_run && identity.writes === false)
  await waitFor(
    () => api.views().some((v) => v.page === 'debug' && v.ready && v.adapter === 'cmsis-dap'),
    'DAPLink adapter',
  )
  const dap = await call('flash')
  assert(dap.dry_run && dap.command.includes('interface/cmsis-dap.cfg'))
  log('PASS ST-Link, DAPLink and serial dry runs including editor adapter selection')
  await vscode.commands.executeCommand('workbench.action.closeAllEditors')
  fs.writeFileSync(
    path.join(root, 'host-pass.json'),
    JSON.stringify({
      version: vscode.version,
      installed: ext.extensionPath,
      commands: expected.length,
      checks: 'passed',
    }),
  )
}
exports.run = async function () {
  try {
    await suite()
  } catch (e) {
    log(e.stack || String(e))
    throw e
  }
}
