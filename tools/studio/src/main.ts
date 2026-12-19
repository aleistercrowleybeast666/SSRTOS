import { Json, Raw, Snapshot, cli, request, signal, cleanError } from './api'
import {
  $,
  dirty,
  info,
  log,
  model,
  Page,
  pageName,
  pages,
  protectedMode,
  profile,
  showError,
  state as s,
} from './state'
import {
  action,
  bind,
  btn,
  esc,
  field,
  installWidgets,
  note,
  panel,
  resetWidgets,
  row,
  stack,
  tabbar,
  tag,
  tools,
} from './widgets'
import { hardware, kernel, pcb } from './hardware'
import { applications, permissions, services, timing } from './applications'
import { graph, mountGraph } from './graph'
import { analysis, compiler, debug, verification } from './reports'
import { icon, logo } from './icons'

let timer = 0,
  previous = ''
let checking: Promise<boolean> | null = null
const title = (s: string) => s.split(/[\\/]/).pop() || s
function confirm(title: string, detail: string, yes: string): Promise<boolean> {
  const dialog = $<HTMLDialogElement>('#confirm')
  dialog.querySelector('h2')!.textContent = title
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
  s.driverManifest = 'driver.toml'
  s.path = snapshot.path
  s.raw = snapshot.raw
  s.realtime = null
  s.realtimeFailed = false
  s.revision = snapshot.revision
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
  if (!s.dirty) {
    info('磁盘配置未改变。')
    return
  }
  window.clearTimeout(timer)
  if (checking) await checking
  const saved = await cli<Snapshot & { saved: string[]; backup?: string }>('save', {
    data: proposal(),
  })
  assign(saved)
  if (saved.backup) log('保存前备份  ' + saved.backup)
  info(saved.saved.length ? '已保存 ' + saved.saved.join('、') : '内容未改变')
}
async function navigate(page: Page) {
  if (!pageName(page) || s.busy || !s.path) return
  if (page !== 'toml' && s.isText) {
    if (!(await check()) || !s.preview?.model) {
      info('请修复 TOML 后再切换到表单。')
      return
    }
    s.model = s.preview.model
    s.isText = false
  }
  if (page === 'toml' && s.dirty && !s.isText) {
    if (!(await check()) || !s.preview?.model) {
      info('请修复表单错误后再查看转换结果。')
      return
    }
    s.raw = { ...s.preview.raw }
    s.isText = true
  }
  s.page = page
  s.showNew = false
  render()
  if (['analysis', 'verify'].includes(page) && !s.dirty && !s.report) await loadReport(true)
  if (page === 'build' && !s.doctor) await command('doctor')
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
  return pages.find((p) => p[0] === page)?.[0] ?? 'hardware'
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
async function readReport(silent: boolean, external?: Json) {
  const attempt = ++reading
  const revision = s.revision,
    sim = s.sim,
    page = s.page
  try {
    const r = await cli('report', { sim })
    if (attempt === reading && revision === s.revision && !s.dirty && sim === s.sim && s.page === page) {
      s.report = r
      if (external?.action !== 'impact') s.impact = r.impact
      const confirmed = external?.action === 'verify' ? external.result : s.verified
      s.verified =
        confirmed &&
        confirmed.elf_sha256 === r.image.elf_sha256 &&
        confirmed.bin_sha256 === r.image.bin_sha256
          ? confirmed
          : null
      render()
    }
  } catch (e) {
    if (attempt === reading && revision === s.revision && sim === s.sim && s.page === page) {
      s.report = s.verified = null
      if (external?.action !== 'impact') s.impact = null
      render()
    }
    if (!silent) throw e
  }
}
async function openProject() {
  const snapshot = await cli<Snapshot>('editor')
  s.selectedApp = 0
  s.selectedLink = -1
  s.positions.clear()
  s.zoom = 1
  s.ioc = null
  s.wireSource = ''
  s.graphScroll = { x: 0, y: 0 }
  s.logs = []
  s.sim = false
  s.observation = s.last = s.report = s.verified = s.impact = null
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
  s.page = 'hardware'
  assign(snapshot)
}
async function switchProject(op: 'pick' | 'new' | 'reload') {
  if (
    s.dirty &&
    !(await confirm('放弃未保存的修改？', '继续后，当前草稿将被磁盘内容替换。', '放弃并继续'))
  )
    return
  if (op !== 'reload') {
    const chosen = await request<Json | null>(op, {
      data: op === 'new' ? { template: s.template, name: s.newName } : {},
    })
    if (!chosen) return
  }
  await openProject()
  info('已打开 ' + title(s.path))
}
const labels: Record<string, string> = {
  new: '新建工程',
  pick: '打开工程',
  save: '保存配置',
  reload: '重新载入',
  build: '编译固件',
  verify: '复核证据',
  test: 'QEMU 测试',
  doctor: '检测工具链',
  generate: '生成代码',
  report: '读取报告',
  'port-check': '移植检查',
  scaffold: '生成应用入口',
  'driver-preview': '预览驱动包',
  'driver-stage': '核对并加入草稿',
  impact: '分析变更',
  realtime: '验证实时性假设',
  'realtime-check': '复核实时性证据',
  'realtime-matrix': '验证多架构假设',
  'realtime-matrix-check': '复核多架构证据',
  clean: '清理输出',
  bench: '台架操作',
  validate: '校验配置',
}
function status() {
  const modal = $('#busy'),
    issue = $('#issue'),
    bar = $('#status'),
    toast = $('#toast')
  if (!modal || !bar || !issue || !toast) return
  const result = $('#sdram-summary')
  if (result) {
    const p = s.preview?.sdram
    result.textContent = s.checking
      ? '正在试算…'
      : s.error || !p
        ? '等待有效配置'
        : `容量 ${p.bytes / 1048576} MiB　·　SDCLK ${p.sdclk_floor_hz} Hz　·　刷新计数 ${p.sdrtr_count}　·　链接 0 B`
  }
  const d = s.diagnostic
  modal.hidden = !s.busy
  $('#busy-label').textContent = s.busy + '…'
  $('#workspace').inert = !!s.busy
  $('#topbar').inert = !!s.busy
  $('#navigation').inert = !!s.busy
  const diag = d
    ? `${d.code}  ${d.file}${d.line ? ' · ' + d.line + ' 行 ' + d.column + ' 列' : ''}  ${d.field}  ${d.message}`
    : s.error || s.notice
  issue.hidden = !diag
  issue.classList.toggle('error', !!s.error)
  $('#issue-text').textContent = diag
  const summary = s.busy || (s.checking ? '检查中' : s.error ? '请检查' : '配置就绪')
  bar.innerHTML = `<span>${icon('pulse', 14)} SSRTOS ${esc(s.catalog.version ?? '0.1')}</span>${s.path ? `<span>${esc(model()?.hardware.mcu ?? 'TOML')}</span><span>${esc(summary)}</span><span class="save-state">${s.dirty ? '● 有未保存的更改' : '已载入磁盘版本'}</span>` : ''}<span class="host-tag">${esc(s.host)}</span>`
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
  if (name === 'validate' && s.dirty) {
    if (await check()) info('草稿校验通过')
    return
  }
  const timing = name.startsWith('realtime')
  const beforeSave =
    (timing ||
      ['build', 'test', 'generate', 'verify', 'scaffold', 'impact', 'report', 'port-check'].includes(
        name,
      )) &&
    s.dirty
  if (
    beforeSave &&
    !(await confirm(
      '保存并继续？',
      '将通过 CLI 校验并保存当前草稿，随后执行“' + labels[name] + '”。',
      '保存并继续',
    ))
  )
    return
  if (
    name === 'clean' &&
    !(await confirm(
      '清理构建目录？',
      '移除 SDK 管理的生成目录和历史构建。源码、配置与保存备份会保留。',
      '清理',
    ))
  )
    return
  window.clearTimeout(timer)
  if (checking) await checking
  const label = labels[name] ?? name
  const previousError = s.error
  const previousVersion = s.version
  if (
    ['test', 'build', 'clean', 'verify', 'report', 'generate', 'save'].includes(name) ||
    (name === 'bench' && options.execute)
  )
    s.observation = null
  s.busy = label
  s.error = ''
  s.notice = ''
  s.diagnostic = null
  status()
  try {
    await Promise.allSettled(reportReads)
    if (beforeSave) await save()
    if (name === 'pick' || name === 'new' || name === 'reload') {
      await switchProject(name)
    } else if (name === 'save') {
      await save()
    } else if (name === 'driver-preview' || name === 'driver-stage') {
      const stamp = s.version
      if (s.dirty) throw new Error('导入前请先保存工程。')
      const pending = s.driverPlan
      s.driverPlan = null
      const app = model().system.apps[s.selectedApp].name
      const data = { owner: app, manifest: s.driverManifest, grant: s.driverGrant }
      const result = await cli('driver-preview', { data })
      if (s.dirty || stamp !== s.version || s.revision !== result.revision || app !== result.app)
        throw new Error('配置与磁盘版本不同。重新载入后再预览。')
      if (name === 'driver-stage') {
        if (!pending || pending.plan !== result.plan || pending.app !== app)
          throw new Error('驱动内容有变化，请再次预览。')
        s.model = result.model
        s.driverGrant = false
        dirty()
        info('驱动已加入草稿。保存后再构建。')
      } else {
        s.driverPlan = result
      }
    } else if (name === 'bench') {
      s.terminal += '\n> ss ' + options.action + (options.execute ? ' --execute' : '  [预演]') + '\n'
      const result = await request('bench', { ...options, dev: protectedMode() })
      if (options.action === 'inspect' && options.execute && result.inspection) {
        if (s.sim) s.report = s.impact = s.verified = null
        s.sim = false
        s.observation = result
        s.terminal += 'SSD1 · ' + result.observed_utc + ' · 第 ' + result.inspection.ticks + ' 拍'
      }
      s.terminal +=
        (result.output ?? '') +
        (result.log ?? '') +
        (result.dry_run ? JSON.stringify(result, null, 2) : '') +
        '\n'
      s.last = result
    } else {
      const dev = protectedMode()
      const sim = s.sim && ['impact', 'verify', 'report'].includes(name)
      if (name === 'scaffold') {
        const plan = await cli('scaffold')
        if (!plan.preview.length) {
          info(plan.manual.length ? '需手工建立入口  ' + plan.manual.join('、') : '入口文件均已存在。')
          return
        }
        if (!(await confirm('创建应用源码？', plan.preview.map((v: Json) => v.file).join('\n'), '创建')))
          return
      }
      const revision = s.revision
      if (timing) {
        s.realtime = null
        if ((await cli<Snapshot>('editor')).revision !== revision)
          throw new Error('磁盘配置已改动。重新载入后才能验证实时性。')
      }
      const result = await cli(name, { dev, sim, apply: name === 'scaffold' })
      if (timing) {
        const current = await cli<Snapshot>('editor')
        if (s.dirty || current.revision !== revision || s.revision !== revision)
          throw new Error('验证期间配置有变化。请重新载入并检查。')
        s.realtime = result
        s.realtimeFailed = false
        info(label + '完成 · ' + result.theorems + ' 条定理 · 请分别核对时限和延迟条件')
      }
      if (name !== 'doctor') s.last = result
      log('ss ' + name + '  ✓')
      if (name === 'doctor') s.doctor = result
      if (name === 'validate') {
        info('配置校验通过')
      }
      if (name === 'report') {
        s.report = result
        s.impact = result.impact
      }
      if (name === 'impact') {
        s.impact = result
        info('影响分析完成')
      }
      if (name === 'verify') {
        s.verified = result
        info('固件和构建记录已复核')
        await loadReport(true)
      }
      if (name === 'port-check') {
        info('移植配置检查通过，实板仍待验证。')
      }
      if (name === 'scaffold') info('已生成 ' + result.created.join('、'))
      if (name === 'generate') {
        info('已生成配置代码')
        log(result.output)
      }
      if (name === 'test' || name === 'build') {
        s.sim = name === 'test'
        s.verified = null
        if (result.simulation) log(result.simulation)
        log(result.elf)
        log(result.report)
        info(`${label}完成 · Flash ${result.flash_programmed} B · RAM ${result.ram_reserved} B`)
        await loadReport(true)
      }
      if (name === 'clean') {
        s.report = s.impact = s.last = s.verified = s.realtime = null
        s.realtimeFailed = false
        info('已清理生成目录。')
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
    if (name === 'report') {
      s.report = s.impact = s.verified = null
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
      btn('校验', () => command('validate'), { icon: 'check' }),
      btn('重新载入', () => command('reload'), { icon: 'reset' }),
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
    const line = s.diagnostic?.file === s.rawFile + '.toml' ? s.diagnostic.line : 0
    $('#numbers').innerHTML = area.value
      .split('\n')
      .map((_, i) => (line === i + 1 ? `<b>${i + 1}</b>` : i + 1))
      .join('\n')
    $('#numbers').scrollTop = area.scrollTop
  }
}
function home() {
  const dictionary: Record<string, string> = {
    minimal: '极简静态线程',
    components: 'C 与 Rust 组件互联',
    minimal_led: 'GPIO 指示灯参考',
    driver: 'MAX6675 传感器驱动',
    shell: '串口命令与服务',
    m0: 'Cortex-M0 抢占验证',
    blocks: '固定块池与零拷贝传递',
    events: '事件链与多源聚合',
    frames: 'C / Rust 消息、字节流与等待集',
    m0plus: 'Cortex-M0+ Rust 通信',
    m33: 'Cortex-M33 浮点与栈下限',
    realtime: '周期任务与停止延迟',
    partition: '时间分区与逐节拍记录',
    observer: '在线查看线程、预算与故障',
    incremental: '独立分区变更验证',
  }
  const cards = s.catalog.templates
    .map(
      (
        t: Json,
      ) => `<button type="button" class="template ${s.template === t.id ? 'selected' : ''}" data-template="${esc(t.id)}" ${action(
        () => {
          s.template = t.id
          render()
        },
      )}>
    <span>${icon(t.mode === 'Protected' ? 'shield' : t.connections ? 'wire' : 'chip', 22)}${tag(t.mode, t.mode === 'Protected' ? 'amber' : '')}</span>
    <b>${esc(dictionary[t.id] || t.id)}</b>
    <code>${esc(t.id)}</code>
    <small>${esc(t.mcu)} · ${t.apps} 应用</small></button>`,
    )
    .join('')
  return `<div class="welcome">
    <div class="welcome-title"><span class="eyebrow">SSRTOS　/　DEVELOPMENT STUDIO</span><h1>新建工程</h1><p>从参考模板开始。已有工程可直接打开两份 TOML 所在的目录。</p></div>
    ${panel(
      '选择模板',
      `<div class="templates">${cards}</div>`,
      btn('打开已有工程', () => command('pick'), { icon: 'open' }),
    )}
    ${panel(
      '项目位置',
      stack(
        row(
          field('工程名称', s, 'newName', { local: true, placeholder: 'my_control' }),
          btn('选择父目录并创建', () => command('new'), {
            icon: 'new',
            kind: 'primary',
            id: 'create',
          }),
        ),
        note('工程名以英文字母开头，可使用字母、数字和下划线。已有文件的目录不会被覆盖。'),
      ),
    )}
    ${
      s.path
        ? btn(
            '返回 ' + title(s.path),
            () => {
              s.showNew = false
              render()
            },
            { icon: 'back' },
          )
        : ''
    }</div>`
}
function navigation() {
  let links = ''
  for (const [i, [id, glyph, label, hint]] of pages.entries()) {
    const group = (
      { 0: '目标平台', 2: '系统设计', 8: '构建与验证', 12: '配置文件' } as Record<number, string>
    )[i]
    if (group) links += `<div class="group">${group}</div>`
    links += `<button type="button" data-page="${id}" ${!s.path ? 'disabled' : ''} class="nav-link ${s.page === id && !s.showNew && s.path ? 'active' : ''}" title="${label} · ${hint}" ${action(() => navigate(id))}>${icon(glyph, 17)}<span>${label}</span></button>`
  }
  return `<aside id="navigation"><div class="brand">${logo()}<span>SSStudio</span></div><div class="nav-scroll">${links}</div>
    <div class="nav-bottom"><button class="nav-link" title="新建工程" ${action(() => {
      s.showNew = true
      render()
    })}>${icon('new')}<span>新建工程</span></button>
    <button class="nav-link" title="打开工程" ${action(() => command('pick'))}>${icon('open')}<span>打开工程</span></button></div></aside>`
}
function header() {
  const project = s.path && !s.showNew
  return `<header id="topbar">${btn(
    '',
    () => {
      s.sidebar = !s.sidebar
      render()
    },
    { kind: 'quiet square', icon: 'menu', title: '切换导航' },
  )}
  <div class="breadcrumb" title="${esc(s.path)}"><b>${esc(project ? model()?.system.name || title(s.path) : 'SSRTOS')}<em id="change-mark"></em></b>${icon('next', 14)}<span>${project ? pageName(s.page) : '工程起点'}</span></div>
  ${
    project
      ? tools(
          tag(protectedMode() ? 'Protected · 开发版' : 'Standard', protectedMode() ? 'amber' : 'green'),
          btn('保存', () => command('save'), {
            icon: 'save',
            id: 'save',
            title: '保存配置 (Ctrl+S)',
          }),
          btn('校验', () => command('validate'), { icon: 'check', id: 'validate' }),
          btn(
            profile().simulation_only ? '运行仿真' : protectedMode() ? '构建开发版' : '构建',
            () => command(profile().simulation_only ? 'test' : 'build'),
            {
              icon: 'run',
              kind: 'primary',
              id: 'quick-build',
              title: '构建固件 (Ctrl+Shift+B)',
            },
          ),
        )
      : tag('V0.1 · ' + s.host)
  }</header>`
}
function render() {
  const before = $('#workspace')?.scrollTop || 0
  const active = s.path && !s.showNew
  const key = active ? s.path + s.page : 'home'
  resetWidgets()
  const views: Record<Page, () => string> = {
    hardware,
    pcb,
    kernel,
    apps: applications,
    connections: graph,
    permissions,
    timing,
    services,
    build: compiler,
    analysis,
    verify: verification,
    debug,
    toml: raw,
  }
  const body = active ? views[s.page]() : home()
  const head = pages.find((p) => p[0] === s.page)!
  const metric =
    s.page === 'connections' && active
      ? tools(
          tag(model().system.apps.length + ' 应用'),
          tag(model().system.topics.length + ' 主题'),
          tag(model().system.connections.length + ' 连线', 'green'),
        )
      : ''
  $('#root').className = s.sidebar ? '' : 'compact-nav'
  $('#root').innerHTML = `${navigation()}<section class="workspace-column">${header()}
    <div id="issue" hidden>${icon('info')}<span id="issue-text"></span>${btn(
      '',
      () => {
        s.notice = ''
        s.error = ''
        s.diagnostic = null
        status()
      },
      { icon: 'close', title: '收起提示', kind: 'quiet square' },
    )}</div>
    <main id="workspace"><div class="page page-${active ? s.page : 'home'}">
    ${active ? `<div class="page-head"><h1>${head[2]}<small>${head[3]}</small></h1>${metric}</div>` : ''}${body}</div></main></section>
    <footer id="status"></footer><div id="toast" hidden></div><div id="busy" hidden><div><i class="spinner"></i><span id="busy-label"></span>${btn(
      '停止进程',
      async () => {
        await request('cancel')
      },
      { kind: 'quiet small', busy: true },
    )}</div></div>`
  if (previous === key) $('#workspace').scrollTop = before
  previous = key
  if (active && s.page === 'connections') mountGraph()
  if (active && s.page === 'toml') {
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
    verified: s.verified?.elf_sha256,
    review: s.impact?.review,
    realtime: s.realtime?.theorems,
  })
}
async function start() {
  Object.assign(s, { render, status, schedule, navigate, command, confirm })
  installWidgets()
  window.addEventListener('keydown', (e) => {
    if (
      (e.ctrlKey || e.metaKey) &&
      !s.busy &&
      s.path &&
      !s.showNew &&
      !$('#confirm').hasAttribute('open')
    ) {
      if (e.key.toLowerCase() === 's') {
        e.preventDefault()
        void command('save')
      }
      if (e.key.toLowerCase() === 'b' && e.shiftKey) {
        e.preventDefault()
        void command(profile().simulation_only ? 'test' : 'build')
      }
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
    s.observation = s.report = s.impact = s.verified = null
    if (update.result) {
      s.sim = update.action === 'test'
      if (update.action === 'impact') s.impact = update.result
      if (['analysis', 'verify'].includes(s.page)) void loadReport(true, update)
    }
    render()
  })
  window.addEventListener('studio-changed', () => {
    reading++
    s.observation = s.report = s.impact = s.verified = s.realtime = null
    s.realtimeFailed = false
    s.notice = '磁盘文件已改动。请在配置源码中重新载入，避免覆盖外部修改。'
    render()
  })
  window.addEventListener('studio-output', (e) => {
    s.terminal = (s.terminal + String((e as CustomEvent).detail.text)).slice(-131072)
    if (s.page === 'debug' && $('#console')) $('#console').textContent = s.terminal
  })
  const intro = await request('init')
  s.host = intro.host
  s.catalog = await cli('catalog')
  if (intro.project) {
    try {
      await openProject()
      if (model() && intro.page) s.page = pickedPage(intro.page)
    } catch (e) {
      s.error = cleanError(e)
    }
  }
  render()
  if (s.path && ['analysis', 'verify'].includes(s.page)) await loadReport(true)
}
start().catch((e) => {
  $('#root').textContent = 'SSStudio 初始化失败　' + cleanError(e)
  signal('failed', { message: cleanError(e) })
})
