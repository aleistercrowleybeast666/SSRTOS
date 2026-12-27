import { partitionSummary } from './internal-data'
import { Json, Raw, Snapshot, cli, request, signal, cleanError, CliError } from './api'
import { failedChecks, matchesImage, reviewStatus } from './checks'
import { $, currentApp, dirty, info, log, model, Page, pageName, pages, profile, showError, state as s } from './state'
import { action, bind, btn, esc, installWidgets, resetWidgets, row, tabbar, tag, tools } from './widgets'
import { code, currentFile, mountCode, resetCode, sourceAction } from './code'
import { clockTree, resetClock } from './clock-tree'
import { assessProject, migration, resetAssessment } from './migration'
import { hardware, kernel, memoryLimits, pcb } from './hardware'
import { resolvedDma } from './io-dma'
import { applications, permissions, services, timing } from './applications'
import { graph, mountGraph, unmountGraph } from './graph'
import { initialCamera } from './map-view'
import { structure, drivers, overviewTitle } from './overview'
import { analysis, compiler, debug, verification } from './reports'
import { icon, logo } from './icons'
import { environment, detect } from './environment'
import { home, mountHome, resetHome } from './home'
import { applyAppearance, appearance, type Appearance, tr } from './locale'

let timer = 0,
  previous = ''
let checking: Promise<boolean> | null = null
const title = (s: string) => s.split(/[\\/]/).pop() || s
function confirm(title: string, detail: string, yes: string): Promise<boolean> {
  const dialog = $<HTMLDialogElement>('#confirm')
  dialog.querySelector('h2')!.textContent = title
  dialog.querySelector('button')!.textContent = tr('取消')
  dialog.querySelector('p')!.textContent = detail
  dialog.querySelectorAll('button').forEach((b) => {
    b.onclick = () => dialog.close(b.value)
    if (b.value === 'yes') b.textContent = yes
  })
  return new Promise((resolve) => {
    dialog.onclose = () => resolve(dialog.returnValue === 'yes')
    dialog.returnValue = ''
    dialog.showModal()
    dialog.querySelector('button')?.focus()
  })
}
function proposal() {
  return s.isText
    ? { raw: s.raw, revision: s.revision }
    : { model: model(), base: s.raw, revision: s.revision }
}
function assign(snapshot: Snapshot) {
  s.driverPlan = null
  s.driverGrant = false
  s.portCheck = null
  s.driverManifest = 'driver.toml'
  s.path = snapshot.path
  s.raw = snapshot.raw
  s.realtime = null
  s.realtimeFailed = false
  s.revision = snapshot.revision
  s.diskStale = false
  s.preview = snapshot
  s.model = snapshot.model!
  s.isText = !snapshot.model
  s.dirty = false
  s.checking = false
  s.version++
  s.diagnostic = snapshot.diagnostic ?? null
  s.error = s.diagnostic ? s.diagnostic.message : ''
  if (!snapshot.model) {
    s.page = 'toml'
    s.rawFile = s.diagnostic?.file === 'hardware.toml' ? 'hardware' : 'system'
  }
  signal('dirty', { dirty: false })
}
async function check() {
  window.clearTimeout(timer)
  if (checking) await checking
  if (s.sourceDirty) return false
  if (!s.dirty) return !!s.model
  const version = s.version
  s.checking = true
  status()
  const running = (async () => {
    try {
      const preview = await cli<Snapshot>('draft', { data: proposal() })
      if (s.version !== version) return false
      s.preview = preview
      s.error = ''
      s.diagnostic = null
      s.checking = false
      status()
      return true
    } catch (e) {
      if (s.version === version) {
        s.preview = undefined
        showError(e)
        numbers()
      }
      return false
    }
  })()
  checking = running
  try {
    return await running
  } finally {
    if (checking === running) checking = null
  }
}
function schedule() {
  window.clearTimeout(timer)
  timer = window.setTimeout(() => {
    if (!s.busy) void check()
  }, 400)
}
async function save() {
  if (s.sourceDirty) return sourceAction('source-save', {}, assign)
  if (!s.dirty) {
    info(tr('磁盘配置未改变。'))
    return
  }
  window.clearTimeout(timer)
  if (checking) await checking
  const saved = await cli<Snapshot & { saved: string[]; backup?: string }>('save', {
    data: proposal(),
  })
  assign(saved)
  if (saved.backup) log(tr('保存前备份') + '  ' + saved.backup)
  info(saved.saved.length ? tr('已保存') + ' ' + saved.saved.join('、') : tr('内容未改变'))
}
async function navigate(page: Page) {
  if (!pageName(page) || s.busy || !s.path) return
  if (s.sourceDirty) {
    if (page === 'code') return
    if (!(await confirm(tr('保存源码后继续？'), tr('当前文件有未保存的内容。'), tr('保存并继续')))) return
    await command('save')
    if (s.sourceDirty) return
  }
  if (page !== 'toml' && s.isText) {
    if (!(await check()) || !s.preview?.model) {
      info(tr('请修复 TOML 后再切换到表单。'))
      return
    }
    s.model = s.preview.model
    s.isText = false
  }
  if (page === 'toml' && s.dirty && !s.isText) {
    if (!(await check()) || !s.preview?.model) {
      info(tr('请修复表单错误后再查看转换结果。'))
      return
    }
    s.raw = { ...s.preview.raw }
    s.isText = true
  }
  if ((page === 'structure' || page === 'drivers') && s.dirty && !s.isText) {
    // Finish the current CLI preview before projecting driver requirements.
    // A failed draft remains editable, with the original diagnostic visible.
    await check()
  }
  if (page !== 'connections') s.wireSource = ''
  if (isMap(page) && !isMap(s.page)) {
    s.selectedLink = -1
    s.focusTopic = ''
  }
  if (page === 'connections' && s.page !== 'connections') s.showInspector = true
  closeNavigation()
  s.page = page
  s.showNew = false
  render()
  if (['analysis', 'verify'].includes(page) && !s.dirty && !s.report && !s.checkError) await loadReport(true)
  if (page === 'code' && !s.dirty) await command('source-list')
  if (page === 'build' && !s.doctor) await command('doctor')
  if (page === 'environment') await detect(true)
  if (page === 'migration') await assessProject()
}
function pickedPage(page: string): Page {
  if (page === 'dap' && model() && !s.busy && ['f407', 'g474', 'h743'].includes(profile().driver)) {
    if (s.bench.adapter !== 'cmsis-dap') {
      s.observation = null
      Object.assign(s.bench, { adapter: 'cmsis-dap', probe: '', confirm: '', halt: false })
      s.terminal = ''
    }
    return 'debug'
  }
  return pages().find((p) => p[0] === page)?.[0] ?? 'structure'
}
let reading = 0
// Automatic report reads take a shared CLI project lock. A subsequent
// command may need the exclusive lock even if this page has changed.
const reportReads = new Set<Promise<void>>()
async function loadReport(silent = false, external?: Json) {
  const pending = readReport(silent, external)
  reportReads.add(pending)
  try {
    await pending
  } finally {
    reportReads.delete(pending)
  }
}
function applyReport(report: Json, external?: Json) {
  if (
    !report?.image ||
    report.mode !== model().system.mode ||
    report.project !== model().system.name ||
    report.mcu !== model().hardware.mcu ||
    report.simulation !== s.sim
  )
    throw new Error(tr('报告与当前工程或目标不匹配。请重新载入并检查。'))
  // A report can change without changing the binary (e.g. a source comment).
  // Only bind a fresh verify reply from the same operation and target.
  const confirmed = external?.action === 'verify' ? external.result : null
  if (confirmed && !matchesImage(confirmed, report))
    throw new Error(tr('复核结果与当前映像不匹配。请重新读取工程并复核。'))
  s.report = report
  s.verified = confirmed
  s.checkError = null
  if (external?.action !== 'impact') s.impact = report.impact
}
async function readReport(silent: boolean, external?: Json) {
  const attempt = ++reading
  const version = s.version,
    sim = s.sim,
    page = s.page
  const current = () =>
    attempt === reading && version === s.version && !s.dirty && sim === s.sim && s.page === page
  try {
    const r = await cli('report', { sim })
    if (current() && (await cli<Snapshot>('editor')).revision !== s.revision)
      throw new Error(tr('磁盘配置已变化。请重新载入后再操作。'))
    if (current()) {
      applyReport(r, external)
      render()
    }
  } catch (e) {
    if (current()) {
      s.report = s.verified = null
      if (external?.action !== 'impact') s.impact = null
      if (external?.action === 'verify') {
        s.checkError = failedChecks(e instanceof CliError ? e.reply : undefined)
        showError(e)
      }
      render()
    }
    if (!silent) throw e
  }
}
async function openProject() {
  installProject(await cli<Snapshot>('editor'), 'hardware')
}
function installProject(snapshot: Snapshot, page: Page = 'structure') {
  s.appTab = 'threads'
  s.focusTopic = ''
  s.driverFocus = ''
  unmountGraph()
  s.showInspector = true
  s.selectedApp = 0
  s.selectedLink = -1
  s.positions.clear()
  s.camera = initialCamera()
  s.ioc = null
  resetClock()
  resetAssessment()
  resetCode()
  s.wireSource = ''
  s.logs = []
  s.sim = false
  s.observation = s.last = s.report = s.verified = s.impact = s.checkError = null
  s.terminal = ''
  s.notice = ''
  Object.assign(s.bench, {
    target: '',
    confirm: '',
    probe: '',
    port: '',
    send: '',
    adapter: 'stlink',
    halt: false,
  })
  s.showNew = false
  s.page = page
  assign(snapshot)
}
async function switchProject(op: 'pick' | 'new' | 'reload') {
  if (
    (s.dirty || s.sourceDirty) &&
    !(await confirm(tr('放弃未保存的修改？'), tr('继续后，当前草稿将被磁盘内容替换。'), tr('放弃并继续')))
  )
    return
  if (op !== 'reload') {
    const chosen = await request<Json | null>(op, {
      data:
        op === 'new' ? {
          template: s.template, name: s.newName, mcu: s.starterMcu, shared: s.sharedSdk,
          appFolders: s.appFolders && s.catalog.templates.some((t: Json) => t.id === s.template && t.app_folders),
        } : {},
    })
    if (!chosen) return
  }
  const snapshot = await cli<Snapshot>('editor')
  installProject(snapshot, op === 'reload' && s.page === 'drivers' ? 'drivers' : 'structure')
  info(tr('已打开') + ' ' + title(s.path))
}
function actionLabels(): Record<string, string> {
  return {
    new: tr('新建工程'),
    pick: tr('打开工程'),
    save: s.sourceDirty ? tr('保存文件') : tr('保存配置'),
    'source-list': tr('读取源码'),
    'source-read': tr('读取源码'),
    'source-create': tr('新建文件'),
    'source-rename': tr('重命名'),
    'ioc-apply': tr('导入硬件配置'),
    'ioc-review': tr('重新比较'),
    reload: tr('重新载入'),
    build: tr('编译固件'),
    verify: tr('复核证据'),
    test: tr('QEMU 测试'),
    doctor: tr('检测工具链'),
    generate: tr('生成代码'),
    report: tr('读取报告'),
    'port-check': tr('移植检查'),
    scaffold: tr('生成应用入口'),
    entry: tr('生成 .ssrtos'),
    'driver-preview': tr('预览驱动包'),
    'driver-stage': tr('核对并加入草稿'),
    impact: tr('分析变更'),
    realtime: tr('验证实时性假设'),
    'realtime-check': tr('复核实时性证据'),
    'realtime-matrix': tr('验证多架构假设'),
    'realtime-matrix-check': tr('复核多架构证据'),
    clean: tr('清理输出'),
    bench: tr('台架操作'),
    validate: tr('校验配置'),
  }
}
function status() {
  const modal = $('#busy'),
    issue = $('#issue'),
    bar = $('#status'),
    toast = $('#toast')
  if (!modal || !bar || !issue || !toast) return
  const allocation = $('#dma-plan')
  if (allocation) allocation.innerHTML = resolvedDma()
  const preview = $('#memory-limits')
  if (preview) {
    const limits = s.preview?.memory_limits
    preview.hidden = !!(s.checking || (s.error && !s.diagnostic?.layout) || !limits)
    preview.textContent = limits && !preview.hidden ? memoryLimits(limits) : ''
  }
  const dataArea = $('#data-partition')
  if (dataArea) {
    const p = s.preview?.internal_data
    dataArea.hidden = !!(s.checking || s.error || !p)
    dataArea.textContent = p && !dataArea.hidden ? partitionSummary(p) : ''
  }
  const result = $('#sdram-summary')
  if (result) {
    const p = s.preview?.sdram
    const pads = $('#fmc-pads')
    if (pads) {
      pads.hidden = !!(s.checking || s.error || !p?.pin_choices)
      if (!pads.hidden && p) {
        const selected = model().hardware.devices.find((d) => d.name === 'FMC')?.pins ?? []
        const choices = Object.entries(p.pin_choices as Record<string, string[]>).sort(([left], [right]) =>
          left.localeCompare(right, 'en', { numeric: true }),
        )
        const routes = choices.map(
          ([signal, pins]) =>
            signal.slice(4) +
            ' ' +
            (p.startup_enabled ? pins.filter((v) => selected.includes(v)) : pins).join('/'),
        )
        pads.textContent =
          (p.startup_enabled ? tr('已核对配置引脚') : tr('待分配引脚')) + ' · ' + routes.join('　')
      }
    }
    result.textContent = s.checking
      ? tr('正在试算…')
      : s.error || !p
        ? tr('等待有效配置')
        : `${tr('容量')} ${p.bytes / 1048576} MiB　·　SDCLK ${p.sdclk_floor_hz} ${tr('Hz　·　刷新计数')} ${p.sdrtr_count}　${tr('·　链接 0 B')}`
  }
  for (const el of document.querySelectorAll<HTMLElement>('[data-timer-plan]')) {
    const t = s.preview?.timers?.[el.dataset.timerPlan!]
    el.hidden = !!(s.checking || s.error || s.sourceDirty || s.checkError || !t)
    el.textContent = el.hidden
      ? ''
      : [
          t.external_encoder ? tr('外部编码器') : t.source_hz + ' Hz',
          'PSC ' + t.psc,
          'ARR ' + t.arr,
          ...(t.external_encoder
            ? []
            : [tr('标称计数周期频率') + ' ' + Number(t.nominal_hz.toPrecision(9)) + ' Hz']),
          'CCR (' + (t.units === 'count' ? tr('计数') : 'µs') + ')',
        ].join('  ·  ')
  }
  const clockSummary = $('#clock-summary')
  if (clockSummary) {
    const r = s.preview?.rates
    clockSummary.textContent =
      s.checking || !r || s.error
        ? tr('等待有效配置')
        : [
            ['CPU', r.cpu_hz],
            ['SysTick', r.systick_hz],
            ['AHB', r.ahb_hz],
            ['APB1', r.apb1_hz],
            ['APB2', r.apb2_hz],
            ['TIM APB1', r.tim_apb1_hz],
            ['TIM APB2', r.tim_apb2_hz],
            [tr('预算定时器'), r.budget_hz],
          ]
            .filter((x) => x[1])
            .map(([k, v]) => k + ' ' + v / 1000000 + ' MHz')
            .join('  ·  ')
  }
  const d = s.diagnostic
  modal.hidden = !s.busy
  $('#busy-label').textContent = s.busy + '…'
  $('#workspace').inert = !!s.busy
  $('#topbar').inert = !!s.busy
  if ($('#navigation')) $('#navigation').inert = !!s.busy
  const diagnostic = d
    ? `${d.code}  ${d.file}${d.line ? (appearance.language === 'en' ? ` · line ${d.line}, column ${d.column}` : ` · ${d.line} 行 ${d.column} 列`) : ''}  ${d.field}  ${d.message}`
    : s.error
  const diag = s.diskStale
    ? [diagnostic, tr('磁盘配置已变化。保留当前内容，请核对后重新载入。')].filter(Boolean).join('\n')
    : diagnostic || (s.notice ? tr(s.notice) : '')
  const reload = $<HTMLButtonElement>('[data-id=issue-reload]')
  if (reload) reload.hidden = !s.diskStale
  issue.hidden = !diag
  issue.classList.toggle('error', !!s.error)
  const hint =
    d?.code === 'SS503' && d.layout
      ? d.field === 'flash_bytes'
        ? tr(
            '内核 Flash 超出分区。核对启动布局、保留扇区和芯片容量后再调整 Flash 上限，或精简驱动并复核应用分区。',
          )
        : tr('内核 RAM 或异常栈超出分区。核对 RAM 区域、静态缓冲和应用分区。')
      : ''
  $('#issue-text').textContent = hint ? hint + ' ' + diag : diag
  const summary = s.busy || (s.checking ? tr('检查中') : s.error ? tr('请检查') : tr('配置就绪'))
  bar.innerHTML = `<span>${icon('pulse', 14)} SSRTOS ${esc(s.catalog.version ?? '0.1')}</span>${s.path && !s.showNew ? `<span>${esc(model()?.hardware.mcu ?? 'TOML')}</span><span>${esc(summary)}</span><span class="save-state">${s.diskStale ? tr('磁盘已有新版本') : s.dirty ? tr('● 有未保存的更改') : tr('已载入磁盘版本')}</span>` : ''}<span class="host-tag">${esc(s.host)}</span>`
  const jump = $<HTMLButtonElement>('[data-id=jump-source]')
  if (jump) jump.hidden = !d || d.field !== 'source' || s.dirty
  const saveSource = $<HTMLButtonElement>('[data-id=source-save]')
  if (saveSource) saveSource.disabled = !s.sourceDirty
  for (const el of document.querySelectorAll<HTMLButtonElement>(
    '.file-row,[data-id=source-new],[data-id=source-rename]',
  ))
    if (s.sourceDirty) el.disabled = true
  const review = $<HTMLElement>('[data-id=port-review]')
  if (review) review.hidden = !s.portCheck || s.dirty
  toast.hidden = !s.toast
  toast.textContent = s.toast
  const saveButton = $<HTMLButtonElement>('[data-id=save]')
  if (saveButton) {
    saveButton.disabled = !s.dirty
    saveButton.classList.toggle('changed', s.dirty)
  }
  const marks = $<HTMLElement>('#change-mark')
  if (marks) marks.textContent = s.dirty ? ' •' : ''
}

async function command(name: string, options: Json = {}) {
  if (s.busy) return
  if (name === 'validate' && s.sourceDirty) {
    info(tr('编译以检查源码。'))
    return
  }
  if (name === 'validate' && s.dirty) {
    if (await check()) info(tr('草稿校验通过'))
    return
  }
  const timing = name.startsWith('realtime')
  const artifact = ['build', 'test', 'verify', 'report', 'impact'].includes(name)
  const inspect = artifact || name === 'port-check'
  const beforeSave =
    (timing ||
      ['build', 'test', 'generate', 'verify', 'scaffold', 'impact', 'report', 'port-check'].includes(name)) &&
    s.dirty
  if (
    beforeSave &&
    !(await confirm(
      tr('保存并继续？'),
      tr('将通过 CLI 校验并保存当前草稿，随后执行“') +
        actionLabels()[name] +
        (appearance.language === 'en' ? '”.' : '”。'),
      tr('保存并继续'),
    ))
  )
    return
  if (
    name === 'clean' &&
    !(await confirm(
      tr('清理构建目录？'),
      tr('移除 SDK 管理的生成目录和历史构建。源码、配置与保存备份会保留。'),
      tr('清理'),
    ))
  )
    return
  window.clearTimeout(timer)
  if (checking) await checking
  const label = actionLabels()[name] ?? name
  const previousError = s.error
  const previousVersion = s.version
  if (
    ['test', 'build', 'clean', 'verify', 'report', 'generate', 'save'].includes(name) ||
    (name === 'bench' && options.execute)
  )
    s.observation = null
  if (['build', 'verify', 'test', 'clean', 'save', 'generate', 'source-create', 'scaffold'].includes(name))
    resetAssessment()
  s.busy = label
  if (name === 'port-check') s.portCheck = s.last = null
  s.toast = ''
  s.error = ''
  s.notice = ''
  s.diagnostic = null
  status()
  try {
    await Promise.allSettled(reportReads)
    if (beforeSave) await save()
    if ((inspect || name === 'scaffold') && (await cli<Snapshot>('editor')).revision !== s.revision)
      throw new Error(tr('磁盘配置已变化。请重新载入后再操作。'))
    if (name === 'pick' || name === 'new' || name === 'reload') {
      await switchProject(name)
    } else if (name === 'entry') {
      const result = await cli('entry')
      info((result.created ? tr('已生成') : tr('工程文件已存在')) + ' · ' + result.entry)
    } else if (name === 'save') {
      await save()
    } else if (name === 'ioc-apply' || name === 'ioc-review') {
      if (s.dirty || !s.ioc || s.revision !== s.ioc.revision)
        throw new Error(tr('配置与磁盘版本不同。重新载入后再预览。'))
      const chosen = { ...s.iocBoard, prefer: s.iocPrefer }
      if (name === 'ioc-apply') {
        if (!s.ioc.can_apply || s.iocChoice !== JSON.stringify(chosen)) throw new Error(tr('请先重新比较。'))
        if (
          !(await confirm(
            tr('导入硬件配置'),
            tr('仅写入已核对的 hardware.toml 并保留备份。'),
            tr('写入硬件配置'),
          ))
        )
          return
        const published = await request(name, { data: { ...chosen, review: s.ioc.review } })
        if (!published.applied || !published.saved || published.review !== s.ioc.review)
          throw new Error(tr('请先重新比较。'))
        assign(published.saved)
        s.ioc = null
        s.observation = s.report = s.last = s.impact = s.verified = s.checkError = null
        if (published.saved.backup) log(tr('保存前备份') + '  ' + published.saved.backup)
        info(tr('已保存') + ' hardware.toml')
      } else {
        const preview = await request(name, { data: chosen })
        if (preview.revision !== s.revision) throw new Error(tr('磁盘配置已变化。请重新载入后再操作。'))
        s.ioc = preview
        s.iocChoice = JSON.stringify(chosen)
      }
    } else if (name.startsWith('source-')) {
      await sourceAction(name, options, assign)
      if (options.diagnostic) {
        s.diagnostic = options.diagnostic
        s.error = options.diagnostic.message
      }
    } else if (name === 'driver-preview' || name === 'driver-stage') {
      const stamp = s.version
      if (s.dirty) throw new Error(tr('导入前请先保存工程。'))
      const pending = s.driverPlan
      s.driverPlan = null
      const app = model().system.apps[s.selectedApp].name
      const data = { owner: app, manifest: s.driverManifest, grant: s.driverGrant }
      const result = await cli('driver-preview', { data })
      if (s.dirty || stamp !== s.version || s.revision !== result.revision || app !== result.app)
        throw new Error(tr('配置与磁盘版本不同。重新载入后再预览。'))
      if (name === 'driver-stage') {
        if (!pending || pending.plan !== result.plan || pending.app !== app)
          throw new Error(tr('驱动内容有变化，请再次预览。'))
        s.model = result.model
        s.driverGrant = false
        dirty()
        info(tr('驱动已加入草稿。保存后再构建。'))
      } else {
        s.driverPlan = result
      }
    } else if (name === 'bench') {
      s.terminal += '\n> ss ' + options.action + (options.execute ? ' --execute' : '  ' + tr('[预演]')) + '\n'
      const result = await request('bench', options)
      if (options.action === 'inspect' && options.execute && result.inspection) {
        if (s.sim) s.report = s.impact = s.verified = null
        s.sim = false
        s.observation = result
        s.terminal +=
          'SSD1 · ' +
          result.observed_utc +
          ' ' +
          tr('· 第') +
          ' ' +
          result.inspection.ticks +
          (appearance.language === 'en' ? '' : ' 拍')
      }
      s.terminal +=
        (result.output ?? '') +
        (result.log ?? '') +
        (result.dry_run ? JSON.stringify(result, null, 2) : '') +
        '\n'
      s.last = result
    } else {
      const sim = s.sim && ['impact', 'verify', 'report'].includes(name)
      if (name === 'scaffold') {
        const plan = await cli('scaffold')
        if (!plan.preview.length) {
          info(
            plan.manual.length
              ? tr('需手工建立入口') + '  ' + plan.manual.join('、')
              : tr('入口文件均已存在。'),
          )
          return
        }
        if (
          !(await confirm(tr('创建应用源码？'), plan.preview.map((v: Json) => v.file).join('\n'), tr('创建')))
        )
          return
        if ((await cli<Snapshot>('editor')).revision !== s.revision)
          throw new Error(tr('磁盘配置已变化。请重新载入后再操作。'))
      }
      const revision = s.revision
      if (timing) {
        s.realtime = null
        if ((await cli<Snapshot>('editor')).revision !== revision)
          throw new Error(tr('磁盘配置已改动。重新载入后才能验证实时性。'))
      }
      const result = await cli(name, { sim, apply: name === 'scaffold' })
      if (inspect && (s.dirty || (await cli<Snapshot>('editor')).revision !== revision))
        throw new Error(tr('磁盘配置已变化。请重新载入后再操作。'))
      if (timing) {
        const current = await cli<Snapshot>('editor')
        if (s.dirty || current.revision !== revision || s.revision !== revision)
          throw new Error(tr('验证期间配置有变化。请重新载入并检查。'))
        s.realtime = result
        s.realtimeFailed = false
        info(label + tr('完成 ·') + ' ' + result.theorems + ' ' + tr('条定理 · 请分别核对时限和延迟条件'))
      }
      if (name !== 'doctor') s.last = result
      log('ss ' + name + '  ✓')
      if (name === 'doctor') s.doctor = result
      if (name === 'validate') {
        info(tr('配置校验通过'))
      }
      if (name === 'report') applyReport(result)
      if (name === 'impact') {
        s.impact = result
        s.report = s.verified = s.checkError = null
        await loadReport(true, { action: 'impact' })
        info(tr('影响分析完成'))
      }
      if (name === 'verify') {
        s.verified = null
        await loadReport(false, { action: name, result })
        if (!s.verified) throw new Error(tr('复核结果与当前映像不匹配。请重新读取工程并复核。'))
        info(tr('构建检查') + ' · ' + reviewStatus(result))
      }
      if (name === 'port-check') {
        const { hardware, system } = model()
        const c = result.capabilities
        if (
          result.part !== hardware.mcu ||
          result.board !== hardware.board ||
          (c && (c.mcu !== hardware.mcu || c.board !== hardware.board || c.mode !== system.mode))
        )
          throw new Error(tr('报告与当前工程或目标不匹配。请重新载入并检查。'))
        s.portCheck = result
      }
      if (name === 'scaffold') {
        const manual = result.manual.length ? ' · ' + tr('未生成入口，需手工建立') + ' ' + result.manual.join('、') : ''
        info(tr('已生成') + ' ' + result.created.join('、') + manual)
      }
      if (name === 'generate') {
        info(tr('已生成配置代码'))
        log(result.output)
      }
      if (name === 'test' || name === 'build') {
        s.sim = name === 'test'
        s.verified = s.checkError = null
        if (result.simulation) log(result.simulation)
        log(result.elf)
        log(result.report)
        await loadReport(false)
        info(`${label}${tr('完成 · Flash')} ${result.flash_programmed} B · RAM ${result.ram_reserved} B`)
      }
      if (name === 'clean') {
        s.report = s.impact = s.last = s.verified = s.realtime = s.checkError = null
        s.realtimeFailed = false
        info(tr('已清理生成目录。'))
      }
    }
  } catch (e) {
    showError(e)
    log(cleanError(e))
    if (timing) {
      s.realtime = null
      s.realtimeFailed = true
    }
    if (name === 'bench') s.terminal += cleanError(e) + '\n'
    if (artifact) {
      s.report = s.last = s.impact = s.verified = null
      s.checkError = failedChecks(e instanceof CliError ? e.reply : undefined)
    }
  } finally {
    s.busy = ''
    if (s.dirty && !s.error && s.version === previousVersion) {
      s.error = previousError
      schedule()
    }
    render()
  }
}
function raw() {
  const body = s.raw[s.rawFile]
  return `<div class="raw-editor">${row(
    tabbar(
      [
        ['hardware', 'hardware.toml'],
        ['system', 'system.toml'],
      ],
      s.rawFile,
      (id) => {
        s.rawFile = id as keyof Raw
        render()
      },
    ),
    tools(
      btn(tr('生成 .ssrtos'), () => command('entry'), { icon: 'file', kind: 'quiet', id: 'entry' }),
      btn(tr('校验'), () => command('validate'), { icon: 'check' }),
      btn(tr('重新载入'), () => command('reload'), { icon: 'reset' }),
    ),
  )}
    <div class="source-editor"><pre id="numbers"></pre><textarea id="source" aria-label="TOML" wrap="off" spellcheck="false" ${bind(
      (el) => {
        s.raw[s.rawFile] = el.value
        dirty(true)
        numbers()
      },
    )}>${esc(body)}</textarea></div></div>`
}
function numbers() {
  const area = $<HTMLTextAreaElement>('#source')
  if (area) {
    const name = s.page === 'code' ? currentFile() : s.rawFile + '.toml'
    const line = s.diagnostic && s.diagnostic.file === name ? s.diagnostic.line : 0
    $('#numbers').innerHTML = area.value
      .split('\n')
      .map((_, i) => (line === i + 1 ? `<b>${i + 1}</b>` : i + 1))
      .join('\n')
    $('#numbers').scrollTop = area.scrollTop
  }
}
function changeAppearance(update: Partial<Appearance>, focus: string) {
  const source = document.querySelector<HTMLTextAreaElement>('#source')
  const selection = source && [
    source.selectionStart,
    source.selectionEnd,
    source.scrollTop,
    source.scrollLeft,
  ]
  if (update.language && update.language !== appearance.language) s.toast = ''
  applyAppearance(update, true)
  s.sidebar = !appearance.compact
  signal('appearance', { ...appearance })
  render()
  const next = document.querySelector<HTMLTextAreaElement>('#source')
  if (selection && next) {
    next.setSelectionRange(selection[0], selection[1])
    next.scrollTop = selection[2]
    next.scrollLeft = selection[3]
  }
  document.querySelector<HTMLButtonElement>('[data-id="' + focus + '"]')?.focus({ preventScroll: true })
}

function preferences() {
  const english = appearance.language === 'en'
  const dark = appearance.theme === 'dark'
  return tools(
    btn(english ? '中文' : 'EN', () => changeAppearance({ language: english ? 'zh-CN' : 'en' }, 'language'), {
      id: 'language',
      kind: 'quiet language-button',
      title: english ? '切换到中文' : 'Switch to English',
    }),
    btn('', () => changeAppearance({ theme: dark ? 'light' : 'dark' }, 'theme'), {
      icon: dark ? 'sun' : 'moon',
      id: 'theme',
      kind: 'quiet square',
      title: dark ? tr('切换到浅色主题') : tr('切换到深色主题'),
    }),
  )
}
type Section = { id: Page; label: string; glyph: string; children: Page[] }
function sections(): Section[] {
  return [
    { id: 'structure', label: tr('工程'), glyph: 'layout', children: ['structure', 'drivers'] },
    { id: 'hardware', label: tr('硬件'), glyph: 'chip', children: ['hardware', 'pcb', 'clock', 'migration'] },
    {
      id: 'apps',
      label: tr('应用'),
      glyph: 'apps',
      children: ['apps', 'permissions', 'timing', 'services', 'kernel'],
    },
    { id: 'code', label: tr('代码'), glyph: 'file', children: ['code', 'toml'] },
    {
      id: 'build',
      label: tr('构建'),
      glyph: 'build',
      children: ['build', 'analysis', 'verify', 'environment'],
    },
    { id: 'debug', label: tr('调试'), glyph: 'debug', children: ['debug'] },
  ]
}
// 'connections' remains an addressable command for the native host and VS Code.
const isMap = (page: Page) => page === 'structure' || page === 'connections'
const activeTab = () => isMap(s.page) ? 'structure' : s.page
function subnav() {
  const group = sections().find((section) => section.children.includes(activeTab()))!
  if (group.children.length === 1) return ''
  return `<nav class="subnav" aria-label="${group.label}">${group.children
    .map(
      (id) =>
        `<button type="button" data-subpage="${id}" aria-current="${id === activeTab() ? 'page' : 'false'}" ${action(() => navigate(id))}>${id === 'code' ? tr('源码') : id === 'toml' ? 'TOML' : pageName(id)}</button>`,
    )
    .join('')}</nav>`
}
async function jumpToSource() {
  const d = s.diagnostic
  if (!d || d.field !== 'source' || s.dirty) return
  s.page = 'code'
  s.showNew = false
  await command('source-read', { path: d.file, line: d.line, column: d.column, diagnostic: d })
}
function navigation() {
  let links = ''
  for (const { id, glyph, label, children } of sections()) {
    const selected = children.includes(activeTab())
    links += `<button type="button" data-page="${id}" class="nav-link ${selected ? 'active' : ''}" title="${label}" aria-label="${label}" aria-current="${selected ? 'page' : 'false'}" ${action(() => navigate(id))}>${icon(glyph, 18)}<span>${label}</span></button>`
  }
  return `<aside id="navigation"><div class="brand">${logo()}<span>SSStudio</span></div><div class="nav-scroll">${links}</div>
    <div class="nav-bottom"><button class="nav-link" title="${tr('新建工程')}" ${action(() => {
      resetHome()
      s.showNew = true
      render()
    })}>${icon('new')}<span>${tr('新建工程')}</span></button>
    <button class="nav-link" title="${tr('打开工程')}" ${action(() => command('pick'))}>${icon('open')}<span>${tr('打开工程')}</span></button></div></aside><button tabindex="-1" class="nav-backdrop" aria-label="${tr('关闭导航')}" ${action(closeNavigation)}></button>`
}
const narrow = window.matchMedia('(max-width:980px)')
function closeNavigation() {
  $('#root')?.classList.remove('drawer-open')
  $('[data-id=menu]')?.setAttribute('aria-expanded', String(!narrow.matches && s.sidebar))
}
function toggleNavigation() {
  if (!narrow.matches) return changeAppearance({ compact: s.sidebar }, 'menu')
  const open = $('#root').classList.toggle('drawer-open')
  $('[data-id=menu]')?.setAttribute('aria-expanded', String(open))
  if (open) $('.nav-link.active')?.focus()
}
function header() {
  const project = s.path && !s.showNew
  if (!project)
    return `<header id="topbar" class="home-bar"><div class="home-brand">${logo()}SSStudio</div>${preferences()}</header>`
  return `<header id="topbar">${btn('', toggleNavigation, {
    kind: 'quiet square',
    icon: 'menu',
    title: tr('切换导航'),
    id: 'menu',
  })}
  <div class="breadcrumb" title="${esc(s.path)}"><b>${esc(model()?.system.name || title(s.path))}<em id="change-mark"></em></b></div>
  ${tools(
    tag(model()?.system.mode ?? 'TOML'),
    btn(tr('保存'), () => command('save'), {
      icon: 'save',
      id: 'save',
      title:
        s.page === 'code' && (!s.dirty || s.sourceDirty) ? tr('保存文件 (Ctrl+S)') : tr('保存配置 (Ctrl+S)'),
    }),
    btn(tr('校验'), () => command('validate'), { icon: 'check', id: 'validate' }),
    btn(
      profile().simulation_only ? tr('运行仿真') : tr('构建'),
      () => command(profile().simulation_only ? 'test' : 'build'),
      {
        icon: 'run',
        kind: 'primary',
        id: 'quick-build',
        title: tr('构建固件 (Ctrl+Shift+B)'),
      },
    ),
  )}<div class="preferences">${preferences()}</div></header>`
}
function render() {
  unmountGraph()
  const before = $('#workspace')?.scrollTop || 0
  const active = s.path && !s.showNew
  const key = active ? s.path + '|' + s.page : 'home'
  // A report can resolve after the user has started reading a section.
  // Preserve disclosure state only while rendering the same project and page.
  const expanded = new Map(
    previous === key
      ? Array.from(
          document.querySelectorAll<HTMLDetailsElement>('#workspace details[data-id]'),
          (el) => [el.dataset.id, el.open] as const,
        )
      : [],
  )
  const navScroll = $('.nav-scroll')?.scrollTop ?? 0
  resetWidgets()
  const views: Record<Page, () => string> = {
    structure,
    drivers,
    hardware,
    clock: clockTree,
    migration,
    pcb,
    kernel,
    apps: applications,
    connections: graph,
    permissions,
    timing,
    services,
    build: compiler,
    environment,
    analysis,
    verify: verification,
    debug,
    toml: raw,
    code: () => code(numbers),
  }
  const body = active ? views[s.page]() : home()
  const projectPage = active && (isMap(s.page) || s.page === 'drivers')
  const heading = !active ? '' : projectPage
    ? `<div class="project-bar">${subnav()}${overviewTitle()}</div>`
    : `<div class="page-head"><h1>${pageName(s.page)}</h1></div>${subnav()}`
  $('#root').className = !active ? 'home-layout' : s.sidebar ? '' : 'compact-nav'
  $('#root').innerHTML = `${active ? navigation() : ''}<section class="workspace-column">${header()}
    <div id="issue" hidden>${icon('info')}<span id="issue-text"></span>${btn(tr('重新载入'), () => command('reload'), {id: 'issue-reload', kind: 'quiet small'})}${btn(tr('转到错误'), jumpToSource, { id: 'jump-source', kind: 'quiet small' })}${btn(
      '',
      () => {
        s.notice = ''
        s.error = ''
        s.diagnostic = null
        status()
      },
      { icon: 'close', title: tr('收起提示'), kind: 'quiet square' },
    )}</div>
    <main id="workspace"><div class="page page-${active ? s.page : 'home'}${active && isMap(s.page) ? ' page-map' : ''}">
    ${heading}${body}</div></main></section>
    <footer id="status"></footer><div id="toast" hidden></div><div id="busy" hidden><div><i class="spinner"></i><span id="busy-label"></span>${btn(
      tr('停止进程'),
      async () => {
        await request('cancel')
      },
      { kind: 'quiet small', busy: true },
    )}</div></div>`
  for (const el of document.querySelectorAll<HTMLDetailsElement>('#workspace details[data-id]')) {
    if (expanded.has(el.dataset.id)) el.open = expanded.get(el.dataset.id)!
  }
  if (active) {
    $('.nav-scroll').scrollTop = navScroll
    closeNavigation()
  }
  if (previous === key) $('#workspace').scrollTop = before
  previous = key
  if (!active) mountHome()
  if (active && isMap(s.page)) mountGraph()
  if (active && s.page === 'code') mountCode()
  if (active && (s.page === 'toml' || s.page === 'code') && $('#source')) {
    const area = $<HTMLTextAreaElement>('#source')
    area.onscroll = () => {
      $('#numbers').scrollTop = area.scrollTop
    }
    numbers()
  }
  if ($('#console')) $('#console').scrollTop = $('#console').scrollHeight
  document.title = active ? title(s.path) + ' · SSStudio' : 'SSStudio'
  status()
  signal('view', {
    adapter: s.bench.adapter,
    page: active ? s.page : 'home',
    ready: !s.busy,
    dirty: s.dirty,
    image: s.report?.image.elf_sha256,
    verified: s.verified && reviewStatus(s.verified) === 'PASS' ? s.verified.elf_sha256 : undefined,
    checkStatus:
      s.verified || s.report || s.checkError ? reviewStatus(s.verified ?? s.report ?? s.checkError!) : '',
    review: s.impact?.review,
    realtime: s.realtime?.theorems,
  })
}
async function loadCatalog(): Promise<Json> {
  let value: Json
  try {
    value = await cli('catalog', { compactDevices: true })
  } catch (error) {
    // Workspaces may still pin a CLI that predates the transfer format.
    if (!(error instanceof CliError && error.reply.code === 'SS003')) throw error
    return cli('catalog')
  }
  const pool = value.device_pool
  if (pool === undefined) return value
  if (!Array.isArray(pool)) throw new Error(tr('设备目录索引无效，请核对 SDK 版本。'))
  for (const table of Object.values<Json>(value.devices)) {
    for (const [name, id] of Object.entries(table)) {
      if (typeof id !== 'number' || !Number.isInteger(id) || !pool[id]) {
        throw new Error(tr('设备目录索引无效，请核对 SDK 版本。'))
      }
      table[name] = structuredClone(pool[id])
    }
  }
  delete value.device_pool
  return value
}

// Configuration notifications can be duplicated or arrive midway through an
// atomic rename. Only replace a clean map, never a form or a source buffer.
let refreshTimer = 0
function onConfigChange() {
  const path = s.path
  if (!path) return
  window.clearTimeout(refreshTimer)
  refreshTimer = window.setTimeout(() => {
    if (s.path !== path || s.showNew) return
    if (s.busy || checking || reportReads.size) {
      onConfigChange()
      return
    }
    const task = readChangedConfig(path)
    reportReads.add(task)
    void task.finally(() => reportReads.delete(task))
  }, 380)
}
async function readChangedConfig(path: string) {
  const version = s.version
  const page = s.page
  const clean = !s.dirty && !s.sourceDirty
  const warn = () => {
    s.diskStale = true
    s.notice = '磁盘配置已变化。保留当前内容，请核对后重新载入。'
    // Clear any results that still belonged to the previous on-disk configuration.
    // Don't recreate text inputs while someone is editing or confirming an action.
    if (!s.dirty && !s.sourceDirty && !s.busy && !$('#confirm')?.hasAttribute('open') &&
        ['analysis', 'verify', 'build', 'migration', 'drivers'].includes(s.page)) render()
    else status()
  }
  try {
    const next = await cli<Snapshot>('editor')
    if (s.path !== path || s.showNew) return
    if (next.revision === s.revision) {
      if (s.diskStale) {
        s.diskStale = false
        if (s.notice === '磁盘配置已变化。保留当前内容，请核对后重新载入。') s.notice = ''
        status()
      }
      return
    }
    reading++
    resetAssessment()
    s.observation = s.last = s.report = s.impact = s.verified = s.realtime = s.checkError = null
    s.realtimeFailed = false
    s.portCheck = null
    if (!clean || version !== s.version || s.busy || s.dirty || s.sourceDirty || page !== s.page ||
        (page !== 'structure' && page !== 'drivers') || $('#confirm')?.hasAttribute('open')) {
      warn()
      return
    }
    const name = currentApp()?.name
    const focus = s.driverFocus
    installProject(next, page)
    if (next.model) {
      s.selectedApp = Math.max(0, next.model.system.apps.findIndex(a => a.name === name))
      s.driverFocus = focus
    }
    render()
    if (next.model) info(tr('已同步磁盘配置'))
  } catch (e) {
    if (s.path === path && !s.showNew) {
      warn()
      log(cleanError(e))
    }
  }
}

async function start() {
  Object.assign(s, { render, status, schedule, navigate, command, confirm, loadProject: openProject })
  installWidgets()
  narrow.addEventListener('change', closeNavigation)
  window.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && !s.busy && s.path && !s.showNew && !$('#confirm').hasAttribute('open')) {
      if (e.key.toLowerCase() === 'r') {
        e.preventDefault()
        void command('reload')
      }
      if (e.key.toLowerCase() === 's') {
        e.preventDefault()
        void command('save')
      }
      if (e.key.toLowerCase() === 'b' && e.shiftKey) {
        e.preventDefault()
        void command(profile().simulation_only ? 'test' : 'build')
      }
    }
    if (e.key === 'Escape' && $('#root').classList.contains('drawer-open')) {
      closeNavigation()
      $('[data-id=menu]')?.focus()
      return
    }
    if (e.key === 'Escape' && s.wireSource) {
      s.wireSource = ''
      render()
    }
  })
  window.addEventListener('studio-navigate', (e) => {
    void navigate(pickedPage((e as CustomEvent).detail.page))
  })
  window.addEventListener('studio-result', (e) => {
    const update = (e as CustomEvent).detail
    if (s.dirty || s.busy || !s.path || update.revision !== s.revision) return
    if (update.action?.startsWith('realtime')) {
      s.realtime = update.result ?? null
      s.realtimeFailed = !s.realtime
      render()
      return
    }
    reading++
    resetAssessment()
    s.toast = ''
    s.observation = s.report = s.last = s.impact = s.verified = null
    s.checkError = update.result ? null : failedChecks(update.failure)
    if (update.result) {
      s.sim = update.action === 'test'
      if (update.action === 'impact') s.impact = update.result
      if (['analysis', 'verify'].includes(s.page)) void loadReport(true, update)
    }
    render()
  })
  window.addEventListener('studio-changed', onConfigChange)
  window.addEventListener('studio-watch-unavailable', () => {
    s.notice = '无法监视配置目录。改动后请按 Ctrl+R 重新载入。'
    status()
  })
  window.addEventListener('studio-output', (e) => {
    s.terminal = (s.terminal + String((e as CustomEvent).detail.text)).slice(-131072)
    if (s.page === 'debug' && $('#console')) $('#console').textContent = s.terminal
  })
  const intro = await request('init')
  applyAppearance(intro.appearance)
  s.sidebar = !appearance.compact
  if (intro.host !== 'VS Code') signal('appearance', { ...appearance })
  s.host = intro.host
  s.catalog = await loadCatalog()
  if (intro.project) {
    try {
      await openProject()
      if (model()) s.page = pickedPage(intro.page || 'structure')
    } catch (e) {
      s.error = cleanError(e)
    }
  }
  render()
  if (s.path && s.page === 'code') await command('source-list')
  if (s.path && s.page === 'environment') await detect(true)
  if (s.path && s.page === 'migration') await assessProject()
  if (s.path && ['analysis', 'verify'].includes(s.page)) await loadReport(true)
}
start().catch((e) => {
  $('#root').textContent = tr('SSStudio 初始化失败') + '　' + cleanError(e)
  signal('failed', { message: cleanError(e) })
})
