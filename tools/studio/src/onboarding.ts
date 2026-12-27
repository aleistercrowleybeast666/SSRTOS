import { boardInputs, boardOptions } from './board-options'
import { Json } from './api'
import { tr } from './locale'
import { state as s, info } from './state'
import { btn, esc, field, grid, note, panel, row, stack, table, tag, tabbar, toggle, tools } from './widgets'
import { audit, detail, layoutChoice, modeLabels, evidenceLabels, studio, task, stateTag } from './workbench'
import { environment, detect } from './environment'

const boardDefaults = () => ({
  mcu: '',
  ...boardOptions(),
  enable: '',
  endpoints: '',
})
let tab = 'templates',
  board = boardDefaults(),
  hasFile = false,
  fileReport: Json | null = null
let checked = '',
  mode = { template: 'minimal' }
export function resetStarter() {
  tab = 'templates'
  fileReport = null
  mode.template = 'minimal'
  hasFile = false
  board = boardDefaults()
  checked = ''
}
function askIoc(choose: boolean) {
  return task(tr('评估 IOC'), async () => {
    const request = choose ? boardDefaults() : board
    if (choose) {
      fileReport = null
      hasFile = false
      checked = ''
      mode.template = 'minimal'
      board = request
    }
    try {
      const report = await studio('assess-ioc', request, { choose })
      if (report) {
        hasFile = true
        fileReport = report
        checked = JSON.stringify(request)
      }
    } catch (e) {
      hasFile = true
      fileReport = null
      throw e
    }
  })
}
function starter() {
  if (!fileReport || checked !== JSON.stringify(board)) {
    return task(tr('创建前核对'), async () => {
      throw new Error(tr('设备或时钟已变更，请重新评估。'))
    })
  }
  return createPlan('create', { ...board, name: s.newName, template: mode.template, shared: s.sharedSdk })
}
function createPlan(action: 'create' | 'create-card', form: Json) {
  return task(tr('创建前核对'), async () => {
    if (
      s.dirty &&
      !(await s.confirm(tr('放弃未保存的修改？'), tr('继续后，当前草稿将被磁盘内容替换。'), tr('放弃并继续')))
    )
      return
    const plan = await studio(action, form)
    if (!plan) return
    const summary = [
      form.name + ' · ' + plan.mode + ' · ' + plan.mcu,
      (form.shared ? tr('共享 SDK') : tr('工程内 SDK')) + ' · ' + plan.template,
      ...(plan.fatfs
        ? [
            plan.fatfs.controller +
              ' · LBA ' +
              plan.fatfs.first +
              ' … ' +
              plan.fatfs.last +
              ' · ' +
              (plan.fatfs.writable ? tr('可写介质') : tr('只读介质')) +
              (plan.fatfs.idma ? ' · IDMA' : '') +
              ' · ' +
              plan.fatfs.bus_width +
              ' bit',
            plan.fatfs.source.module + ' · ' + tr('保留上游授权，不提供格式化功能。'),
          ]
        : []),
      'hardware.toml\n' + plan.hardware_toml,
      'system.toml\n' + plan.system_toml,
      'SHA-256 · ' + plan.review,
    ]
    if (!(await s.confirm(tr('创建前核对'), summary.join('\n\n'), tr('确认并创建')))) return
    const made = await studio(action, { ...form, review: plan.review }, { apply: true })
    if (!made?.created || made.review !== plan.review) throw new Error(tr('请先重新比较。'))
    await s.loadProject()
    resetStarter()
    info(tr('已创建独立的工程目录。'))
  })
}
const cardDefaults = () => ({
  mcu: 'STM32F407VET6',
  first: '',
  sectors: '',
  mode: 'Protected',
  write_card: false,
  idma: false,
  controller: 'SDMMC1',
  wide: false,
})
let card = cardDefaults()
export function openFatCard() {
  card = cardDefaults()
  if (s.starterMcu && cardTargets().includes(s.starterMcu)) card.mcu = s.starterMcu
  tab = 'fat-card'
  s.render()
}
function cardTargets(): string[] {
  const targets = s.catalog.templates.find((x: Json) => x.id === 'dual_storage')?.starter_mcus ?? []
  return s.catalog.profiles
    .filter(
      (p: Json) =>
        targets.includes(p.mcu) &&
        ['f407', 'h743'].includes(p.driver) &&
        p.flash_bytes >= 262144 &&
        (s.catalog.devices[p.mcu]?.SDIO || s.catalog.devices[p.mcu]?.SDMMC1),
    )
    .map((p: Json) => p.mcu)
}
function fatCard() {
  const targets = cardTargets()
  const h7 = !!s.catalog.devices[card.mcu]?.SDMMC1
  const dual = h7 && !!s.catalog.devices[card.mcu]?.SDMMC2
  const second = dual && card.controller === 'SDMMC2'
  const local = { local: true }
  const create = () =>
    createPlan('create-card', {
      name: s.newName,
      template: 'dual_storage',
      shared: s.sharedSdk,
      mcu: card.mcu,
      first: card.first,
      sectors: card.sectors,
      idma: h7 && card.idma,
      sdmmc2: second,
      wide: card.wide,
      standard: card.mode === 'Standard',
      write_card: card.write_card,
    })
  return panel(
    tr('SD 卡与 FatFs'),
    stack(
      note(tr('创建独立的文件服务和 RAM 日志应用。示例读取已有的 SS000000.BIN 文件。')),
      grid(
        field(tr('工程名称'), s, 'newName', local),
        field(tr('目标芯片'), card, 'mcu', {
          ...local,
          choices: targets,
          render: true,
          onChange: () => {
            card.idma = false
            card.controller = 'SDMMC1'
          },
        }),
        dual
          ? field(tr('卡控制器'), card, 'controller', {
              ...local,
              choices: ['SDMMC1', 'SDMMC2'],
              render: true,
            })
          : '',
        field(tr('运行模式'), card, 'mode', { ...local, choices: ['Protected', 'Standard'] }),
      ),
      grid(
        field(tr('起始扇区'), card, 'first', { ...local, placeholder: 'LBA' }),
        field(tr('扇区数'), card, 'sectors', { ...local, placeholder: '≥ 128' }),
      ),
      note(
        (second ? 'SDMMC2' : h7 ? 'SDMMC1' : 'SDIO') +
          (second
            ? card.wide
              ? ' · PB14 / PB15 / PB3 / PB4 / PC1 / PA0 · '
              : ' · PB14 / PC1 / PA0 · '
            : card.wide
              ? ' · PC8–PC12 / PD2 · '
              : ' · PC8 / PC12 / PD2 · ') +
          tr('按 512 字节扇区分配。请核对实际分区范围。'),
      ),
      toggle(
        tr('四线 SD 卡'),
        card,
        'wide',
        second
          ? tr('D1–D3 使用 PB15、PB3 和 PB4。请使用双线 SWD，释放 JTAG 和 SWO 引脚，核对板级上拉。')
          : tr('需要额外连接 PC9、PC10、PC11 和板级上拉。切换失败将终止请求。'),
        { ...local, render: true },
      ),
      h7
        ? toggle(tr('内部 DMA'), card, 'idma', tr('使用独立的 AXI SRAM 缓冲区。硬件行为待验证。'), local)
        : '',
      toggle(tr('允许介质写入'), card, 'write_card', tr('启用写接口及扇区权限。示例仍只发起读取。'), local),
      layoutChoice(),
      note(tr('先选择本地 CubeH7 1.12.1 的 FatFs/src 目录，再选择工程上级目录。')),
      row(
        btn(tr('选择目录并预览'), create, {
          id: 'create-card',
          kind: 'primary',
          icon: 'new',
          disabled: !targets.includes(card.mcu),
        }),
        btn(
          tr('返回模板库'),
          () => {
            tab = 'templates'
            s.render()
          },
          { id: 'card-back' },
        ),
      ),
    ),
    tag('FatFs R0.12c'),
  )
}

function activation(info: Json, isolated: boolean) {
  const summary = info.activation
  if (!summary?.mapped) return ''
  const together = summary.mapped_together
  const statuses = (entry: Json) => {
    const results = [
      stateTag(entry.standard.status, 'Standard'),
      stateTag(entry.protected.status, 'Protected'),
    ]
    return row(...results)
  }
  const failures = (e: Json) =>
    ['standard', 'protected'].map((k) => (e[k].reason ? k + ' · ' + e[k].reason : '')).filter(Boolean)
  const explanations = failures(together)
  const perDevice = Object.entries<Json>(summary.devices).map(([name, d]) => {
    const backend = isolated ? [] : ['HAL', 'LL'].filter((api) => d.standard[api]?.status === 'CANDIDATE')
    const issues = failures(d)
    const keys = d.review_keys ?? []
    return [
      '<b>' + esc(name) + '</b>' + (d.selected ? ' · ' + esc(tr('已选择')) : ''),
      statuses(d),
      stack(
        backend.length ? note(tr('Standard 可选轮询') + ' · ' + backend.join(' / ')) : '',
        keys.length
          ? note(
              tr('待核对属性') + ' · ' + keys.join(', ') + (keys.length < d.annotations ? ' …' : ''),
              'warn',
            )
          : '',
        ...issues.map((t) => note(t, 'warn')),
        !keys.length && !issues.length && !backend.length ? tag('Native') : '',
      ),
    ]
  })
  return `<div data-id="ioc-activation">${stack(
    row(
      tag(
        tr('当前选择') + ' ' + summary.selected.length + ' / ' + summary.mapped,
        summary.selected.length ? '' : 'amber',
      ),
      tag(tr('待核对属性') + ' ' + summary.properties_to_review, summary.properties_to_review ? 'amber' : ''),
    ),
    !summary.selected.length ? note(tr('尚未启用外设。下方模板结果只检查未启用外设的工程。'), 'warn') : '',
    row('<b>' + esc(tr('全部已映射设备同时启用')) + '</b>', statuses(together)),
    ...explanations.map((v) => note(v, 'warn')),
    `<details class="desk-detail" data-id="ioc-individual"><summary>${esc(tr('逐一启用试算'))} · Standard ${summary.individually_configurable.standard}/${summary.mapped} · Protected ${summary.individually_configurable.protected}/${summary.mapped}</summary>${table([tr('控制器'), tr('单独启用'), tr('兼容选项与限制')], perDevice)}
    ${note(tr('使用相同引脚和板级约束，每行仅启用一项。选中的实际组合仍需单独评估。'))}</details>`,
    note(tr('试算只检查默认单应用模板配置，未映射 IP 与原工程代码另行处理。不执行生成、构建或后端切换。')),
  )}</div>`
}

function importIoc() {
  const current = fileReport
  const generic = current?.tier === 'cubemx_standard'
  const overrides = Object.entries(board).some(
    ([key, value]) => key !== 'mcu' && key !== 'keep_clock' && !!value,
  )
  const nativeControls = !generic || overrides
  const variants = { ...current?.standard?.templates, ...current?.protected?.templates }
  const isolated =
    current?.protected?.starter?.template === 'protected_small' ? 'protected_small' : 'protected_app'
  const templates = ['minimal', isolated, ...Object.keys(variants)]
  if (!templates.includes(mode.template)) mode.template = 'minimal'
  const selected =
    mode.template === 'minimal'
      ? current?.standard?.starter
      : mode.template === isolated
        ? current?.protected?.starter
        : variants[mode.template]
  const valid = !!current && checked === JSON.stringify(board)
  const canCreate = valid && selected?.status === 'PASS'
  const choices: Json[] = Array.isArray(current?.devices) ? current.devices : []
  const set = new Set(board.enable.split(',').filter(Boolean))
  const local = { local: true, render: true }
  const reviews = valid && selected?.status === 'PASS' ? (selected.backend_review?.owners ?? {}) : {}
  const backendHint = (name: string) => {
    if (!valid) return ''
    if (!set.has(name)) {
      const d = current?.activation?.devices?.[name]
      const a = selected?.mode === 'Protected' ? d?.protected : d?.standard
      if (!a) return ''
      return tr('单独启用') + ' · ' + a.status
    }
    const entries = Object.values<Json>(reviews)
    if (!entries.length) return ''
    const candidates = ['HAL', 'LL'].filter((api) =>
      entries.some((row) => row[name]?.[api]?.status === 'CANDIDATE'),
    )
    if (!candidates.length) return tr('仅 Native')
    const direct = entries.some((row) =>
      candidates.some((api) => row[name]?.[api]?.path === 'direct_extension'),
    )
    return 'Native · ' + (direct ? tr('可选直接扩展') : tr('可选轮询')) + ' ' + candidates.join(' / ')
  }
  const inventory = choices
    .map((d) => {
      const name = String(d.name),
        selected = set.has(name)
      return `<div class="ioc-endpoint">${toggle(
        name,
        { enabled: selected },
        'enabled',
        [(d.pins || []).join(' · ') || tr('内部资源'), backendHint(name)].filter(Boolean).join(' · '),
        {
          ...local,
          onChange: (v) => {
            if (v) set.add(name)
            else set.delete(name)
            board.enable = [...set].join(',')
          },
        },
      )}${d.irq != null ? tag('IRQ ' + d.irq) : ''}</div>`
    })
    .join('')
  const boardFields = `<details data-id="board-options" class="desk-detail" ${hasFile && !current ? 'open' : ''}><summary>${tr('晶振、电源和型号修正')}</summary>
    ${grid(
      field(tr('精确料号'), board, 'mcu', { ...local, placeholder: tr('从 IOC 读取') }),
      ...(nativeControls ? boardInputs(board) : []),
      !generic ? toggle(tr('保留模板时钟'), board, 'keep_clock', '', local) : '',
    )}
      ${note(tr('只填写已核实的板级信息。未声明的信息不会自动当作实测值。'))}
    </details>`
  return stack(
    panel(
      'STM32CubeMX',
      stack(
        hasFile ? boardFields : '',
        inventory ? '<div class="ioc-choices">' + inventory + '</div>' : '',
        generic
          ? `<div data-id="ioc-reference">${note(tr('通用适配按复位时钟启动，只保留参考引脚。外设尚未启用。仅平坦 Standard 可显式添加 HAL 或 LL。'), 'warn')}${row(tag(tr('参考复位时钟') + ' · ' + current?.clock?.hz + ' Hz'), tag(tr('仅供参考') + ' · ' + (current?.reference_only?.instances?.join(', ') || '—')))}</div>`
          : '',
        hasFile && nativeControls
          ? grid(
              field(tr('启用设备'), board, 'enable', { ...local, placeholder: 'USART2,I2C1' }),
              field(tr('地址与帧 ID'), board, 'endpoints', { ...local, placeholder: 'I2C1=0x3c,CAN1=0x123' }),
            )
          : '',
        hasFile
          ? row(
              btn(tr('重新评估'), () => askIoc(false), { kind: 'soft', id: 'assess-ioc' }),
              !valid ? tag(tr('需重新评估'), 'amber') : '',
            )
          : '',
        current?.unresolved_ip?.length
          ? note(tr('未映射') + ' · ' + current.unresolved_ip.join(', '), 'warn')
          : '',
        current?.manual_import?.includes('FATFS') ? note(tr('FATFS 需单独选择介质、文件系统和卷权限。')) : '',
        current?.manual_import?.includes('FREERTOS')
          ? note(tr('FreeRTOS 任务和同步对象需迁移到 SSRTOS，不会同时启动两个调度器。'))
          : '',
        current?.manual_import?.includes('MEMORYMAP')
          ? note(tr('MEMORYMAP 需核对链接布局、保留区和 DMA 可达性。'))
          : '',
      ),
      btn(hasFile ? tr('更换 IOC') : tr('选择 IOC 文件'), () => askIoc(true), {
        kind: 'primary',
        icon: 'open',
        id: 'pick-ioc',
      }),
      tr('先读取资源，再选择启用的控制器。保留原始文件，不执行 CubeMX 用户代码。'),
    ),
    current && valid
      ? panel(
          tr('移植评估'),
          stack(
            activation(
              current,
              selected?.mode === 'Protected' || mode.template === isolated || mode.template === 'serial_nor',
            ),
            audit(current, mode.template),
            current.clock?.message
              ? note(current.clock.message, current.clock.status === 'PASS' ? '' : 'warn')
              : '',
            current.warnings?.length
              ? detail(
                  'ioc-warnings',
                  tr('导入提示') + ' · ' + current.warnings.length,
                  current.warnings.join('\n'),
                )
              : '',
            detail('ioc-pins', tr('引脚、时钟和中断'), {
              pins: current.pins,
              clock: current.clock,
              reference_only: current.reference_only,
              dma: current.dma_review,
              irq: current.irq_review,
              devices: current.devices,
              annotations: current.annotations,
            }),
          ),
        )
      : '',
    current
      ? panel(
          tr('创建工程'),
          stack(
            grid(
              field(tr('工程名称'), s, 'newName', { local: true }),
              field(tr('工程模板'), mode, 'template', {
                ...local,
                choices: templates,
                choiceLabels: {
                  minimal: 'Standard · C',
                  protected_app: 'Protected · C',
                  protected_small: 'Protected · C · ' + tr('小容量起步模板'),
                  rust_app: 'Standard · Rust',
                  mixed: 'Standard · C + Rust',
                  usb_cdc: 'Standard · USB CDC',
                  serial_nor: 'Protected · QUADSPI / W25Q64JV',
                },
              }),
            ),
            layoutChoice(),
            Object.keys(reviews).length && choices.length
              ? detail('ioc-backends', tr('逐项试算与拒绝原因'), selected?.backend_review)
              : '',
            mode.template === 'serial_nor'
              ? note(tr('仅启用 QUADSPI。独立服务只读第 0 扇区，烧录前核对芯片和 Bank 1 接线。'))
              : '',
            mode.template === 'usb_cdc'
              ? note(tr('显式启用 USB，填写有权使用的 VID 和 PID 后设备才会连接。'))
              : '',
            !canCreate
              ? note(
                  valid
                    ? selected?.reason || tr('所选模板未通过，先处理上方说明。')
                    : tr('设备或时钟已变更，请重新评估。'),
                  'warn',
                )
              : '',
            row(
              btn(tr('选择目录并预览'), starter, {
                id: 'create-ioc',
                icon: 'new',
                kind: 'primary',
                disabled: !canCreate,
              }),
            ),
          ),
        )
      : '',
  )
}

const localDb = { supportClass: '', supportEvidence: '', filter: 'STM32F407V', mcu: 'STM32F407VET6', select: '', generation: '' }
let parts: Json | null = null,
  chosen: Json | null = null,
  details: Json | null = null,
  generated: Json | null = null
function query(op: string) {
  return task(tr('芯片资料'), async () => {
    const { mcu, filter, select, generation } = localDb
    if (op === 'chip-list') {
      parts = await studio(op, { filter })
      return
    }
    if (op === 'assess-chip') {
      chosen = details = generated = null
      chosen = await studio(op, { mcu })
      if (localDb.mcu === mcu && chosen?.recognized && chosen.part) localDb.mcu = chosen.part
      return
    }
    if (op === 'chip-inspect') {
      details = null
      details = await studio(op, { mcu, select })
      return
    }
    const change = await studio(op, op === 'chip-select' ? { generation } : { mcu, select })
    if (change) {
      generated = change
      localDb.generation = change.generation ?? change.active ?? ''
    }
  })
}
function chips() {
  const shown: Json[] = parts?.matches?.slice(0, 30) || []
  const select = (part: string) => {
    localDb.mcu = part
    chosen = details = generated = null
    s.render()
  }
  const target = chosen && chosen.part === localDb.mcu ? chosen : null
  const canStart =
    target?.adapter &&
    (target.tier === 'cubemx_standard' ||
      s.catalog.templates.some((t: Json) => t.id === 'minimal' && t.starter_mcus?.includes(localDb.mcu)))
  const stock = s.catalog.stm32_modes
  // Old embedded SDKs can still be opened. Only merge their selectable modes.
  // Never guess image evidence from a driver name, CPU or MCU family.
  const legacy = stock?.classes
  const groups: Record<string, string[]> = stock?.capabilities ?? (legacy ? {
    unavailable: legacy.unavailable,
    standard_only: legacy.standard_only,
    standard_protected: [...legacy.protected_capable, ...legacy.protected_board_verified].sort(),
  } : {})
  const evidence: Record<string, string[]> = stock?.evidence ?? (legacy ? { board: legacy.protected_board_verified } : {})
  if (!evidence[localDb.supportEvidence]) localDb.supportEvidence = ''
  const labels = modeLabels()
  const all: string[] = stock
    ? Object.values(groups).flat().sort()
    : s.catalog.profiles.filter((p: Json) => p.mcu.startsWith('STM32')).map((p: Json) => p.mcu)
  function matching() {
    const pool = groups[localDb.supportClass] ?? all
    const selected = evidence[localDb.supportEvidence]
    if (!selected) return pool
    const keep = new Set(selected)
    return pool.filter((part) => keep.has(part))
  }
  function applyFilters() {
    const matches = matching()
    if (!matches.includes(localDb.mcu)) select(matches[0] ?? '')
  }
  const listed = matching()
  const protectedTemplate = target?.classification?.protected_template
  const use = (template: string) => {
    s.template = template
    s.starterMcu = localDb.mcu
    tab = 'templates'
    s.render()
  }
  return stack(
    panel(
      tr('已安装平台'),
      stack(
        grid(
          field(tr('精确料号'), localDb, 'mcu', {
            local: true,
            onChange: () => {
              chosen = details = generated = null
            },
            render: true,
          }),
          field(tr('运行能力'), localDb, 'supportClass', {
            local: true,
            choices: ['', ...Object.keys(labels).filter((key) => groups[key])],
            choiceLabels: {
              '': tr('全部料号') + ' · ' + all.length,
              ...Object.fromEntries(Object.entries(groups).map(([k, parts]) => [k, labels[k] + ' · ' + parts.length])),
            },
            onChange: applyFilters,
            render: true,
          }),
          field(tr('验证记录'), localDb, 'supportEvidence', {
            local: true,
            choices: ['', ...Object.keys(evidenceLabels()).filter((key) => evidence[key])],
            choiceLabels: {
              '': tr('全部验证范围'),
              ...Object.fromEntries(Object.entries(evidence).map(([k, parts]) =>
                [k, evidenceLabels()[k] + ' · ' + parts.length])),
            },
            onChange: applyFilters,
            render: true,
          }),
          field(tr('直接选择'), { part: '' }, 'part', {
            local: true,
            choices: ['', ...listed],
            onChange: (v) => {
              if (v) select(v)
            },
          }),
        ),
        !listed.length ? note(tr('所选条件没有匹配的型号。')) : '',
        row(
          btn(tr('评估型号'), () => query('assess-chip'), { id: 'assess-chip', kind: 'primary', disabled: !localDb.mcu.trim() }),
          canStart && target?.classification?.standard_possible !== false
            ? btn(tr('新建 Standard 工程'), () => use('minimal'), { kind: 'soft', id: 'use-chip' })
            : '',
          canStart && target?.protected?.adapter && target.classification?.protected_possible &&
          ['protected_small', 'protected_app'].includes(protectedTemplate)
            ? btn(tr('新建 Protected 工程'), () => use(protectedTemplate), {
                kind: 'soft', id: 'use-protected-chip',
              })
            : '',
        ),
        target ? audit(target) : '',
      ),
      tag(String(listed.length) + ' STM32'),
      tr('按运行能力和已有记录筛选。手动输入完整料号可独立评估。'),
    ),
    panel(
      tr('本地 CubeMX 数据库'),
      stack(
        row(
          field(tr('型号前缀'), localDb, 'filter', { local: true }),
          btn(tr('搜索本地资料'), () => query('chip-list'), { icon: 'search', id: 'find-chip' }),
        ),
        parts
          ? row(
              tag(parts.version),
              tag(tr('资料条目') + ' · ' + parts.count),
              tag(tr('匹配') + ' · ' + parts.matches.length),
            )
          : '',
        parts
          ? table(
              [tr('封装料号'), tr('封装'), 'CPU', 'Flash · KiB', 'RAM · KiB'],
              shown.map((p) => [
                btn(p.part, () => select(p.part), { kind: 'quiet mono small' }),
                esc(p.package),
                esc(p.Core),
                esc(p.Flash),
                esc(p.Ram),
              ]),
            )
          : '',
        parts?.matches?.length > 30 ? note(tr('只显示前 30 项，可缩小搜索范围。')) : '',
        note(tr('x 是料号通配符。生成工程前应核实精确型号。芯片资料留在本机。')),
      ),
    ),
    panel(
      tr('生成芯片描述'),
      stack(
        row(
          tag(localDb.mcu),
          field(tr('外设筛选'), localDb, 'select', {
            local: true,
            placeholder: 'USART2,SPI1',
            onChange: () => {
              details = null
            },
            render: true,
          }),
          btn(tr('读取引脚和 DMA'), () => query('chip-inspect'), { id: 'inspect-chip' }),
        ),
        details
          ? stack(
              row(
                tag(tr('引脚') + ' · ' + Object.keys(details.pads ?? {}).length),
                tag(tr('外设') + ' · ' + Object.keys(details.devices ?? {}).length),
              ),
              detail('chip-pads', tr('引脚复用'), details.pads),
              detail('chip-ip', tr('外设、IRQ 和 DMA'), details.devices),
              detail('chip-caps', tr('内存和启动条件'), {
                memory: details.memory,
                clock: details.clock_tree,
                startup: details.startup,
                warnings: details.warnings,
              }),
              btn(tr('选择目录并生成'), () => query('chip-generate'), { id: 'generate-chip', kind: 'soft' }),
            )
          : '',
        generated ? detail('generated', tr('生成记录'), generated, true) : '',
        row(
          field(tr('历史版本摘要'), localDb, 'generation', { local: true, render: true }),
          btn(tr('切换本地描述版本'), () => query('chip-select'), {
            id: 'select-chip',
            disabled: !/^[0-9a-f]{64}$/.test(localDb.generation),
          }),
        ),
        note(tr('生成的寄存器和实例描述需配套 IP 行为和平台启动代码。仅生成资料不授予构建或实板结论。')),
      ),
    ),
  )
}
export function homeTabs() {
  return `<div class="desk-tabs">${tabbar(
    [
      ['templates', tr('工程模板')],
      ['ioc', tr('导入 IOC')],
      ['chips', tr('芯片资料')],
      ['environment', tr('开发环境')],
    ],
    tab,
    (key) => {
      tab = key
      s.render()
      if (tab === 'environment') void detect(false)
    },
  )}</div>`
}
export function homeContent() {
  if (tab === 'fat-card') return fatCard()
  return tab === 'ioc'
    ? importIoc()
    : tab === 'chips'
      ? chips()
      : tab === 'environment'
        ? environment(false)
        : ''
}
