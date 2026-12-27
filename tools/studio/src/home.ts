import { tr, count } from './locale'
import type { Json } from './api'
import { state as s } from './state'
import { action, bind, btn, esc, field, tag, tools } from './widgets'
import { icon } from './icons'

import { homeTabs, homeContent, resetStarter, openFatCard } from './onboarding'
import { layoutChoice } from './workbench'

let query = ''
let filter = 'all'

export function resetHome() {
  query = ''
  filter = 'all'
  s.starterMcu = ''
  resetStarter()
}

function search() {
  const term = query.trim().toLocaleLowerCase()
  let shown = 0
  for (const item of document.querySelectorAll<HTMLButtonElement>('[data-template]')) {
    const match = filter === 'all' || item.dataset.group === filter
    item.hidden = !match || !(item.dataset.search || '').includes(term)
    if (!item.hidden) shown++
  }
  const count = document.querySelector<HTMLElement>('#template-count')
  if (count) count.textContent = String(shown)
  const empty = document.querySelector<HTMLElement>('#template-empty')
  if (empty) empty.hidden = shown !== 0
}

export function mountHome() {
  search()
}

export function home() {
  if (!s.path && !s.showNew) {
    return `<section class="launch">
      <div class="launch-icon">${icon('layout',28)}</div>
      <h1>${tr('打开 SSRTOS 工程')}</h1>
      <p>${tr('选择 .ssrtos 工程文件，查看应用、连接与设备授权。旧工程也可以打开 system.toml 或 hardware.toml。')}</p>
      ${tools(
        btn(tr('打开已有工程'), () => s.command('pick'), { icon:'open', kind:'primary', id:'open' }),
        btn(tr('新建工程'), () => { resetHome(); s.showNew = true; s.render() }, {icon:'new',id:'launch-new'}),
      )}
    </section>`
  }
  const categories = [
    ['all', tr('全部')],
    ['start', tr('入门')],
    ['comm', tr('通信')],
    ['apps', tr('应用')],
    ['board', tr('硬件')],
    ['timing', tr('实时性')],
    ['protected', tr('隔离与恢复')],
  ]
  const descriptions: Record<string, [string, string]> = {
    minimal: ['start', tr('单线程心跳')],
    components: ['start', tr('C 与 Rust 组件互联')],
    minimal_led: ['start', tr('GPIO 指示灯')],
    c_app: ['start', tr('C 编码器应用')],
    rust_app: ['start', tr('Rust 采样滤波')],
    mixed: ['start', tr('C 与 Rust 互调')],
    ipc: ['comm', tr('线程间通信')],
    frames: ['comm', tr('消息、字节流与等待集')],
    blocks: ['comm', tr('零拷贝块池')],
    events: ['comm', tr('事件链与多源聚合')],
    bus: ['comm', tr('直连与消息总线')],
    control_loop: ['apps', tr('1 kHz 双应用闭环')],
    comprehensive: ['apps', tr('多应用控制系统')],
    shell: ['apps', tr('C 串口控制台')],
    rust_console: ['apps', tr('Rust 控制台与 C 采样')],
    services: ['apps', tr('系统服务自检')],
    telemetry: ['apps', tr('UDP 遥测与 FAT 记录')],
    firmware_check: ['apps', tr('固件分块接收与验签')],
    dynamic: ['apps', tr('C 动态线程与队列')],
    rust_dynamic: ['apps', tr('Rust 动态资源')],
    observer: ['apps', tr('线程与故障快照')],
    sd_fat: ['board', tr('SD 卡 FAT 文件读取')],
    sd_read: ['board', tr('SD 卡只读扇区')],
    driver: ['board', tr('SPI 回环驱动')],
    stepped_io: ['board', tr('分步总线和串口接收中断')],
    f103: ['board', tr('F103 低资源示例')],
    f103_adc: ['board', tr('F103 内部参考采样')],
    g474: ['board', tr('G474 参考板')],
    h743: ['board', tr('H743 参考板')],
    m0: ['board', tr('Cortex-M0 抢占')],
    m0plus: ['board', tr('Cortex-M0+ Rust 通信')],
    m33: ['board', tr('Cortex-M33 浮点与栈')],
    amp: ['board', tr('双核 RISC-V')],
    esp32c3: ['board', tr('ESP32-C3 启动')],
    esp32s3: ['board', tr('ESP32-S3 启动')],
    benchmark: ['timing', tr('调度与通信基准')],
    realtime: ['timing', tr('周期任务与停止延迟')],
    partition: ['timing', tr('时间分区与节拍记录')],
    protected_app: ['protected', tr('单应用隔离起点')],
    protected_small: ['protected', tr('小内存应用分区')],
    protected_memory: ['protected', tr('内存隔离')],
    protected_records: ['protected', tr('定长消息与共享快照')],
    protected_timing: ['protected', tr('预算超限与续跑')],
    protected_device: ['protected', tr('设备权限')],
    protected_recovery: ['protected', tr('应用故障恢复')],
    protected_access: ['protected', tr('通信权限和故障后进度')],
    incremental: ['protected', tr('分区增量验证')],
  }
  const list = new Map<string, Json>(s.catalog.templates.map((row: Json) => [row.id, row]))
  const order = [...new Set([...Object.keys(descriptions), ...list.keys()])]
  const cards = order
    .filter((id) => list.has(id))
    .map((id) => {
      const item = list.get(id)!
      const [group, name] = descriptions[id] ?? ['apps', id]
      const selected = s.template === id
      const glyph = item.mode === 'Protected' ? 'shield' : item.connections ? 'wire' : 'chip'
      const keywords = [name, item.id, item.mcu, item.mode, ...(item.starter_mcus ?? [])]
        .join(' ')
        .toLocaleLowerCase()
      return `<button type="button" class="template ${selected ? 'selected' : ''}" aria-pressed="${selected}" data-template="${esc(id)}" data-group="${esc(group)}" data-search="${esc(keywords)}" ${action(
        () => {
          if (s.template !== id) s.starterMcu = ''
          s.template = id
          s.render()
          document.getElementById('chosen-template')?.scrollIntoView({ block: 'nearest' })
        },
      )}>
      <span>${icon(selected ? 'check' : glyph, 18)}${tag(item.mode)}</span>
      <b>${esc(name)}</b><code>${esc(id)}</code>
      <small>${esc(item.mcu)} · ${esc(count(item.apps, '应用'))}</small>
    </button>`
    })
    .join('')
  const tabs = categories
    .map(
      ([id, label]) =>
        `<button type="button" data-filter="${id}" aria-pressed="${filter === id}" ${action(() => {
          filter = id
          for (const tab of document.querySelectorAll<HTMLButtonElement>('[data-filter]')) {
            tab.setAttribute('aria-pressed', String(tab.dataset.filter === id))
          }
          search()
        })}>${esc(label)}</button>`,
    )
    .join('')
  const selected = list.get(s.template)
  const hint = tr('查找模板或芯片')
  const targets: string[] = selected?.starter_mcus ?? []
  const customStm32 =
    !!s.starterMcu &&
    (selected?.mode === 'Standard' ||
      (selected?.mode === 'Protected' && ['protected_small', 'protected_app'].includes(s.template))) &&
    targets.length > 0 &&
    /^STM32[A-Z0-9]+$/i.test(s.starterMcu) &&
    !s.starterMcu.toUpperCase().startsWith('STM32MP')
  if (!targets.includes(s.starterMcu) && !customStm32) s.starterMcu = ''
  const starterChoices = customStm32 && !targets.includes(s.starterMcu) ? [s.starterMcu, ...targets] : targets
  const starter = targets.length
    ? field(tr('目标芯片'), s, 'starterMcu', {
        choices: ['', ...starterChoices],
        local: true,
        choiceLabels: { '': tr('模板默认') + ' · ' + selected?.mcu },
      })
    : ''
  const create = () => s.command('new')
  const start = homeContent()
  return `<div class="welcome">
    <div class="welcome-title"><h1>${tr('新建工程')}</h1>${tools(
      s.path
        ? btn(
            tr('返回工程'),
            () => {
              s.showNew = false
              s.render()
            },
            { icon: 'back' },
          )
        : '',
      btn(tr('打开已有工程'), () => s.command('pick'), { icon: 'open', id: 'open' }),
    )}</div>
    ${homeTabs()}${
      start ||
      `<div class="project-start panel${starter ? ' with-target' : ''}">
      ${field(tr('工程名称'), s, 'newName', { local: true, placeholder: 'my_control' })}
      <div id="chosen-template" class="field"><span>${tr('已选模板')}</span><b>${icon('file', 16)}${esc(s.template)}</b></div>
      ${starter}
      ${btn(tr('选择父目录并创建'), create, { icon: 'new', kind: 'primary', id: 'create', disabled: !selected })}
      <div class="creation-options">
        ${selected?.app_folders ? `<label class="sdk-layout"><input type="checkbox" data-key="appFolders" ${s.appFolders ? 'checked' : ''} ${bind(
          (el) => { s.appFolders = (el as HTMLInputElement).checked },
        )}><span>${tr('每个应用一个目录')}</span><small>apps/</small></label>` : ''}
        ${layoutChoice()}
      </div>
      ${s.template === 'dual_storage' ? btn(tr('改用 SD 卡与 FatFs'), openFatCard, { id: 'fat-card' }) : ''}
      <p>${selected?.requires_board ? tr('此模板需要实板验证外设，QEMU 仅支持 CPU 测试。') : tr('工程名以字母开头，可含数字和下划线。目标目录必须为空。')}</p>
    </div>
    <div class="template-library">
      <div class="filter-bar"><h2>${tr('模板库')} <span id="template-count" aria-live="polite"></span></h2>
      <label class="template-search">${icon('search', 16)}<input id="template-search" type="search" value="${esc(query)}" aria-label="${esc(hint)}" placeholder="${esc(hint)}" ${bind(
        (el) => {
          query = el.value
          search()
        },
      )}></label></div>
      <div class="category-tabs" role="group" aria-label="${tr('模板分类')}">${tabs}</div>
      <div class="templates">${cards}</div>
      <div id="template-empty" hidden>${tr('没有匹配的模板。')}${btn(
        tr('清除筛选'),
        () => {
          resetHome()
          s.render()
        },
        { kind: 'quiet' },
      )}</div>
    </div>`
    }
  </div>`
}
