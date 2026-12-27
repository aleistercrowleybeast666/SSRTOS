// The project map is a read-only projection of the editor snapshot. Only
// the forms and TOML editor mutate the project. Never infer grants from
// source names, controller presence or a driver package's declared needs.
import type { App, Grant, Json, Link } from './api'
import { count, tr } from './locale'
import { currentApp, model, state as s, bytes, hues, protectedMode } from './state'
import { icon } from './icons'
import { action, blank, btn, esc, field, note, row, stack, tag, tools } from './widgets'
import { formatType } from './ports'
import { graph, focusNode } from './graph'
import { newApp } from './applications'

const sys = () => model().system
const hw = () => model().hardware
const arrow = () => icon('arrow', 13)
const human = (name: string) => `<code title="${esc(name)}">${esc(name)}</code>`
const device = (key: string) => hw().bindings?.[key] ?? key
const sourceOf = (link: Link) =>
  link.from.startsWith('@')
    ? (sys().topics.find((t) => '@' + t.name === link.from)?.source ?? link.from)
    : link.from

function appPage(index: number, tab = 'threads') {
  s.selectedApp = index
  s.appTab = tab
  s.driverPlan = null
  return s.navigate('apps')
}
function goToDriver(app: App) {
  s.driverFocus = app.name
  return s.navigate('drivers')
}
async function source(path: string) {
  if (s.dirty) return
  s.page = 'code'
  await s.command('source-read', { path })
}
function sourceList(names: string[]) {
  return names
    .map(
      (path) => `<button class="map-source" title="${esc(path)}"
      ${s.dirty ? 'disabled' : ''} ${action(() => source(path))}>
      ${icon('file', 14)}<span>${esc(path)}</span>${icon('next', 12)}</button>`,
    )
    .join('')
}
function section(name: string, body: string, extra = '') {
  if (!body) return ''
  return `<section class="map-section"><header><h3>${esc(name)}</h3>${extra}</header>${body}</section>`
}
function jump(label: string, tab: string) {
  return btn(label, () => appPage(s.selectedApp, tab), { kind: 'quiet small' })
}
function routeRow(link: Link, index: number) {
  return `<button type="button" class="map-route" data-route="${index}" ${action(() => {
    s.focusTopic = ''
    s.selectedLink = index
    s.render()
  })}>
    <span>${human(link.from)} ${arrow()} ${human(link.to)}</span>
    <small>${esc(link.channel)} · ${esc(link.capacity)}</small></button>`
}
function inspectHeading(name: string, kind: string, glyph: string, color = 'var(--blue)') {
  return `<div class="map-ident" style="--accent:${color}">
    <i>${icon(glyph, 19)}</i><div><small>${esc(kind)}</small><h2>${esc(name)}</h2></div></div>`
}
function pair(label: string, value: unknown) {
  return `<div class="map-pair"><span>${esc(label)}</span><b>${esc(value)}</b></div>`
}
function routeDetail(c: Link) {
  const endpoint = (value: string) =>
    `<button class="map-jump" ${action(() => focusNode(value.split('.')[0]))}>${esc(value)}</button>`
  return (
    inspectHeading(c.channel, tr('连接属性'), 'wire') +
    section(
      tr('数据流向'),
      `<div class="flow-chain">${endpoint(sourceOf(c))}
      ${c.from.startsWith('@') ? arrow() + endpoint(c.from) : ''} ${arrow()} ${endpoint(c.to)}</div>`,
    ) +
    section(
      tr('传输策略'),
      pair(tr('容量'), c.capacity) +
        pair(tr('溢出处理'), c.overflow) +
        pair(tr('有效期'), c.max_age_ticks ? c.max_age_ticks + ' tick' : '—') +
        pair(tr('静态共享 State'), c.shared ? tr('是') : tr('否')),
    ) +
    section(
      '',
      btn(tr('编辑连接'), () => s.navigate('connections'), { kind: 'soft small', icon: 'wire' }),
    )
  )
}
function topicDetail(name: string, publisher: string) {
  return (
    inspectHeading(name, tr('主题'), 'wire') +
    section(
      tr('发布者'),
      `<button class="map-jump" ${action(() => focusNode(publisher.split('.')[0]))}>${esc(publisher)}</button>`,
    ) +
    section(
      tr('订阅端'),
      sys()
        .connections.map((c, i) => (c.from === name ? routeRow(c, i) : ''))
        .join('') || blank(tr('暂无路由')),
    ) +
    section(
      '',
      btn(tr('编辑连接'), () => s.navigate('connections'), { kind: 'soft small', icon: 'wire' }),
    )
  )
}
function appDetail(app: App) {
  const routes = sys()
    .connections.map((c, i) =>
      sourceOf(c).startsWith(app.name + '.') || c.to.startsWith(app.name + '.') ? routeRow(c, i) : '',
    )
    .join('')
  const packets = app.drivers ?? []
  const packaged = new Set<string>(packets.flatMap((d) => d.sources))
  const appSources = app.sources.filter((name) => !packaged.has(name))
  const granted = [...new Set(app.permissions.map((p) => device(p.device)))]
  const member = (name: string) =>
    `<button class="map-jump" data-member="${esc(name)}" ${action(() => focusNode(name))}>${esc(name)}</button>`
  const owners = sys()
    .apps.filter((a) => a.supervises.includes(app.name))
    .map((a) => member(a.name))
    .join(' ')
  const windows = sys()
    .windows.filter((w) => w.app === app.name)
    .map((w) => pair(tr('起点 · 长度'), w.start_ticks + ' · ' + w.length_ticks + ' tick'))
    .join('')
  const local = app.ipc.map((i) => pair(i.name, i.kind)).join('')
  const threads = app.threads
    .map(
      (t) => `<div class="map-thread">${human(t.entry)}
    <small>${tr('优先级')} ${t.priority} · ${tr('栈')} ${bytes(t.stack_bytes)}</small></div>`,
    )
    .join('')
  const ports = app.ports
    .map(
      (p) => `<div class="map-port"><span>${p.direction === 'Input' ? 'IN' : 'OUT'}</span>
    ${human(p.name)}<small>${esc(formatType(p))}</small></div>`,
    )
    .join('')
  const grants = row(
    ...granted.map((d) => tag(d)),
    ...packets.map((d) => tag(d.name + ' ' + d.version, 'blue')),
  )
  return (
    inspectHeading(
      app.name,
      packets.length ? tr('含驱动包的应用') : tr('应用'),
      'apps',
      hues[s.selectedApp % hues.length],
    ) +
    section(tr('线程'), threads || blank(tr('暂无记录')), jump(tr('编辑'), 'threads')) +
    (app.budget_ticks
      ? section(
          tr('时间调度'),
          pair(tr('预算 / 补充周期'), app.budget_ticks + ' / ' + app.replenish_ticks + ' tick') +
            windows +
            pair(tr('恢复策略'), app.recovery) +
            pair('Flash · RAM', bytes(app.flash_bytes) + ' · ' + bytes(app.ram_bytes)),
          btn(tr('调度'), () => s.navigate('timing'), { kind: 'quiet small' }),
        )
      : '') +
    section(tr('端口'), ports || `<small>${tr('尚未声明端口')}</small>`, jump(tr('编辑端口'), 'ports')) +
    section(tr('应用连接'), routes) +
    section(
      tr('驱动与授权'),
      packets.length || granted.length ? grants : `<small>${tr('无设备授权声明')}</small>`,
      btn(tr('查看'), () => goToDriver(app), { kind: 'quiet small' }),
    ) +
    section(tr('监督目标'), app.supervises.map(member).join(' ')) +
    section(tr('监督方'), owners) +
    section(tr('应用内 IPC'), local, jump(tr('编辑'), 'ipc')) +
    section(tr('应用源码'), sourceList(appSources), s.dirty ? tag(tr('保存后查看')) : '') +
    section(
      tr('驱动包源码'),
      packets
        .map((d) => `<details><summary>${esc(d.name)}</summary>${sourceList(d.sources)}</details>`)
        .join(''),
    ) +
    section(tr('同应用库'), app.libraries.map(human).join(' ')) +
    section(
      '',
      tools(
        btn(tr('生成入口'), () => s.command('scaffold'), { kind: 'small quiet', icon: 'file' }),
        jump(tr('驱动包'), 'drivers'),
      ),
    )
  )
}
export function structure() {
  if (!model()) return ''
  s.selectedApp = Math.max(0, Math.min(s.selectedApp, sys().apps.length - 1))
  const c = sys().connections[s.selectedLink]
  const topic = sys().topics.find((t) => '@' + t.name === s.focusTopic)
  const current = currentApp()
  const detail = c
    ? routeDetail(c)
    : topic
      ? topicDetail(s.focusTopic, topic.source)
      : current
        ? appDetail(current)
        : blank(tr('暂无记录'))
  const buttons = tools(
    btn(
      tr('添加应用'),
      async () => {
        await s.navigate('apps')
        if (s.page === 'apps') newApp()
      },
      { icon: 'new', kind: 'small soft', id: 'map-add' },
    ),
    btn(tr('编辑连接'), () => s.navigate('connections'), {
      icon: 'wire',
      kind: 'small soft',
      id: 'map-edit',
    }),
  )
  return graph(`<div class="map-details" data-id="map-details">${detail}</div>`, buttons, overviewCaption())
}

export function overviewTitle() {
  return tools(
    tag(hw().mcu),
    tag(sys().mode, 'blue'),
    btn(
      'system.toml',
      () => {
        s.rawFile = 'system'
        return s.navigate('toml')
      },
      { icon: 'file', kind: 'small quiet', id: 'map-toml' },
    ),
    btn(tr('重新载入'), () => s.command('reload'), { icon: 'reset', kind: 'small quiet', id: 'map-reload' }),
  )
}

export function overviewCaption() {
  return [
    count(sys().apps.length, '应用'),
    count(
      sys().apps.reduce((n, a) => n + a.threads.length, 0),
      '线程',
    ),
    count(sys().connections.length, '连线'),
    count(sys().topics.length, '主题'),
  ].join('  ·  ')
}

const rightLabels = () =>
  ({
    read: tr('读'),
    write: tr('写'),
    configure: tr('配置'),
    manage: tr('管理'),
    reset: tr('复位'),
    dma: 'DMA',
  }) as Record<string, string>
function grantLine(g: Grant) {
  const physical = device(g.device)
  const right = rightLabels()
  const range = g.first === g.last ? String(g.first) : g.first + '–' + g.last
  return `<div class="grant-line">
    <strong>${esc(g.device)}${physical !== g.device ? ' → ' + esc(physical) : ''}</strong>
    <span>${tr('端点')} ${esc(range)} · ${g.exclusive ? tr('独占') : tr('非独占')}</span>
    <div>${g.rights.map((r) => `<span title="${esc(r)}" class="access-token">${esc(right[r] ?? r)}</span>`).join('')}</div></div>`
}

function packageCard(app: App, d: Json) {
  const needs = d.requires
    .map((r: Json) => {
      // Never show a stale coverage result while a draft is being checked.
      const checked =
        !s.diskStale &&
        !s.checking &&
        !s.error &&
        s.preview?.driver_requirements?.find(
          (item) =>
            item.app === app.name &&
            item.package === d.name &&
            item.interface === r.interface &&
            item.permission.device === r.device &&
            item.permission.first === r.first &&
            item.permission.last === r.last &&
            item.permission.exclusive === r.exclusive,
        )
      const body = checked
        ? grantLine(checked.permission)
        : pair(r.device, r.first + '–' + r.last + (r.exclusive ? ' · ' + tr('独占') : ''))
      const covered = checked ? checked.covering_grants.map((i) => '#' + (i + 1)).join(', ') : ''
      const wider =
        checked &&
        checked.covering_grants.filter((i) => {
          const grant = app.permissions[i]
          const need = checked.permission
          return (
            grant.first < need.first ||
            grant.last > need.last ||
            (grant.exclusive && !need.exclusive) ||
            grant.rights.some((right) => !need.rights.includes(right))
          )
        })
      const settings = Object.entries(r.settings)
        .map(([k, v]) => k + ' = ' + v)
        .join(' · ')
      return `<div class="driver-use">
      <div>${human('ss_driver_' + r.interface)}${
        checked
          ? tag(covered ? tr('对应授权') + ' ' + covered : tr('缺少授权'), covered ? 'green' : 'failed')
          : tag(tr('待校验'))
      }</div>${body}
        ${settings ? pair(tr('外设设置'), settings) : ''}
        ${wider && wider.length ? `<small title="${esc(tr('其中部分授权超出该接口需求。请按应用的全部用途评估。'))}">${tag(tr('权限更宽') + ' #' + wider.map((i) => i + 1).join(', #'), 'amber')}</small>` : ''}</div>`
    })
    .join('')
  return `<article class="package-summary" data-package="${esc(d.name)}">
    ${row(human(d.name), tag(d.version), tag(d.license))}
    ${needs || blank(tr('无新增的外设要求'))}
    <details data-id="package-${esc(app.name)}-${esc(d.name)}"><summary>${tr('包内源码与条件')}</summary>
      ${sourceList(d.sources)}${d.init ? pair(tr('初始化'), d.init) : ''}
      ${pair('MCU', d.targets.join(' · '))}
      ${d.tick_hz ? pair('Tick', d.tick_hz + ' Hz') : ''}
      ${
        Object.keys(d.dependencies).length
          ? pair(
              tr('同应用依赖'),
              Object.entries(d.dependencies)
                .map(([k, v]) => k + ' @ ' + v)
                .join(' · '),
            )
          : ''
      }
      ${d.conditions.map((text: string) => note(text)).join('')}</details>
    </article>`
}

function driverApp(app: App, index: number) {
  const packs = app.drivers ?? []
  const grantHtml = app.permissions
    .map((g, i) => `<div class="grant-item"><b>#${i + 1}</b>${grantLine(g)}</div>`)
    .join('')
  const supervisor = app.supervises.length ? pair(tr('监督目标'), app.supervises.join(' · ')) : ''
  const commands = sys()
    .commands.filter((c) => c.app === app.name)
    .map((c) => c.name)
  return `<article class="panel owner-card" data-owner="${esc(app.name)}">
    <header>${inspectHeading(app.name, packs.length ? tr('含驱动包的应用') : tr('应用'), 'apps', hues[index % hues.length])}
    ${tools(
      btn(
        tr('查看连接'),
        async () => {
          await s.navigate('structure')
          focusNode(app.name)
        },
        { kind: 'small quiet', icon: 'wire' },
      ),
      btn(tr('管理驱动包'), () => appPage(index, 'drivers'), { kind: 'small soft', icon: 'apps' }),
      btn(
        tr('修改授权'),
        () => {
          s.selectedApp = index
          return s.navigate('permissions')
        },
        { kind: 'small soft', icon: 'lock' },
      ),
    )}</header>
    <div class="grant-pair"><div>
       <h3>${tr('驱动包声明需求')}</h3>
       ${packs.map((d) => packageCard(app, d)).join('') || blank(tr('未注册驱动包'))}
    </div><div>
       <h3>${tr('宿主应用授权')} · ${app.permissions.length}</h3>
       ${grantHtml || blank(tr('无设备授权声明'))}
       ${supervisor}
       ${app.libraries.length ? pair(tr('同应用库'), app.libraries.join(' · ')) : ''}
       ${app.flash_bytes || app.ram_bytes ? pair('Flash · RAM', bytes(app.flash_bytes) + ' · ' + bytes(app.ram_bytes)) : ''}
       ${app.shell_control ? pair('Shell', tr('允许控制台控制')) : ''}
       ${commands.length ? pair(tr('命令'), commands.join(' · ')) : ''}
       ${app.budget_ticks ? pair(tr('预算 / 补充周期'), app.budget_ticks + ' / ' + app.replenish_ticks + ' tick') : ''}
    </div></div></article>`
}
export function drivers() {
  if (!model()) return ''
  const names = sys().apps.map((a) => a.name)
  if (!names.includes(s.driverFocus)) s.driverFocus = ''
  const k = sys().kernel
  const software = sys().apps.flatMap((a, i) =>
    !s.driverFocus || s.driverFocus === a.name ? [driverApp(a, i)] : [],
  )
  const controllers = hw()
    .devices.map((d) => {
      const granted = sys().apps.filter((a) => a.permissions.some((g) => device(g.device) === d.name))
      const active = !s.driverFocus || granted.some((a) => a.name === s.driverFocus)
      if (!active) return ''
      const readers = granted.map(
        (a) =>
          `<button class="map-jump" ${action(() => {
            s.driverFocus = a.name
            s.render()
          })}>${esc(a.name)}</button>`,
      )
      return `<div class="board-device" data-controller="${esc(d.name)}">
      ${human(d.name)}${arrow()}${readers.join('') || `<small>${tr('无设备授权声明')}</small>`}
      ${d.dma ? tag(d.dma) : ''}</div>`
    })
    .join('')
  const off = !k.enforce_permissions || !k.mpu
  return stack(
    `<div class="access-head">
      ${field(tr('应用'), s, 'driverFocus', { local: true, choices: ['', ...names], choiceLabels: { '': tr('全部应用') }, render: true })}
      ${row(
        tag('MPU · ' + (k.mpu ? 'ON' : 'OFF'), k.mpu ? 'green' : 'amber'),
        tag(
          tr('设备权限检查') + ' · ' + (k.enforce_permissions ? 'ON' : 'OFF'),
          k.enforce_permissions ? 'green' : 'amber',
        ),
        tag(protectedMode() ? tr('静态预算') : tr('标准模式')),
      )}
      ${btn(tr('资源权限'), () => s.navigate('permissions'), { kind: 'small', icon: 'lock' })}
    </div>`,
    s.dirty && (s.checking || !s.preview || s.error) ? note(tr('未验证的配置草稿'), 'warn') : '',
    note(
      off
        ? tr('存在未启用的隔离机制。授权表仅显示声明，不能据此认定硬件隔离。')
        : tr(
            '包内代码共享宿主的全部权限和地址空间。要缩小可访问范围，请用独立应用承载驱动，只通过端口对外提供服务。',
          ),
      off ? 'warn' : '',
    ),
    controllers
      ? `<section class="panel controller-list"><h3>${tr('片内设备与授权应用')}</h3><div>${controllers}</div></section>`
      : '',
    ...software,
  )
}
