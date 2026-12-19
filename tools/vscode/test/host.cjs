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
  const manifestFile = file('driver.toml')
  fs.writeFileSync(manifestFile.fsPath, 'format = 1\n[[requires]]\ninterface = "spi"\n')
  const manifest = await vscode.workspace.openTextDocument(manifestFile)
  const manifestOptions = await vscode.commands.executeCommand(
    'vscode.executeCompletionItemProvider',
    manifest.uri,
    manifest.positionAt(manifest.getText().indexOf('spi') + 3),
  )
  assert(manifestOptions.items.some((item) => item.label === 'spi_transfer_word'))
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
  fs.writeFileSync(file('sample.rs').fsPath, 'fn read_sample() { let _ = ss::app::read(1); }')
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
  await waitFor(() => api.views().some((v) => v.page === 'hardware' && v.ready), 'configuration webview')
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
  await waitFor(
    () =>
      api
        .views()
        .some(
          (v) =>
            v.page === 'verify' &&
            v.ready &&
            v.verified === proof.elf_sha256 &&
            v.image === proof.elf_sha256,
        ),
    'matched verification and report in webview',
  )
  const timing = await call('realtime')
  assert.equal(timing.deadline_status, 'unknown')
  assert.equal(timing.latency.status, 'unknown')
  assert(timing.theorems > 0 && !timing.hardware_time_proven)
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
            v.page === 'verify' && v.ready && v.review === revised.review && !v.verified && !v.image,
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
