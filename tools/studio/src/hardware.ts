import { boardInputs, boardOptions } from './board-options'
import { dataPartition } from './internal-data'
import { fmcOwner } from './fmc'
import { blockOptions } from './storage'
import { tr } from './locale'
import { Device, Hardware, Json, request } from './api'
import { icon } from './icons'
import { deviceOptions } from './io'
import { reference } from './io-options'
import { refreshRanks } from './adc-order'
import { hasDma } from './io-dma'
import { portReview } from './checks'
import { state as s, profile, model, update, protectedMode, bytes, hex, info } from './state'
import {
  add,
  btn,
  del,
  esc,
  field,
  grid,
  heading,
  input,
  note,
  panel,
  row,
  stack,
  stat,
  table,
  tag,
  toggle,
  tools,
} from './widgets'

function packageDrawing(count: number) {
  // Package silhouette only. Do not present arbitrary pads as physical routes.
  const n = Math.min(48, Math.floor(count / 4))
  const edge = Array.from({ length: n }, (_, i) => `<path d="M${48 + (104 * i) / (n - 1)} 26v13" />`).join('')
  return `<svg class="package" viewBox="0 0 200 200" aria-label="${tr('封装示意')}"><g stroke="#b6d4ff" stroke-width="${76 / n}">${[0, 90, 180, 270].map((d) => `<g transform="rotate(${d} 100 100)">${edge}</g>`).join('')}</g>
    <rect x="36" y="36" width="128" height="128" rx="6" fill="#101d39" stroke="#739bd3"/>
    <rect x="41" y="41" width="118" height="118" rx="4" fill="#1a3154" stroke="#45618b"/>
    <circle cx="50" cy="50" r="3" fill="#62beff"/>
    <g text-anchor="middle" fill="#e1efff" font-family="Consolas, monospace"><text x="100" y="93" font-size="13" font-weight="bold">${esc(model().hardware.mcu.slice(0, 9))}</text>
    <text x="100" y="111" fill="#afcaec" font-size="10">${esc(model().hardware.package)}</text></g>
    <path d="M79 128h42" stroke="#668ac0" stroke-width="3" stroke-dasharray="1 2"/></svg>`
}
function mcuSwap(value: string) {
  const chip = s.catalog.profiles.find((c: Json) => c.mcu === value)
  if (!chip) return
  const hw = model().hardware
  delete hw.clock
  delete hw.platform
  delete hw.target
  s.ioc = null
  Object.assign(hw, {
    cpu_hz: chip.clock_hz,
    package: chip.package,
    flash_bytes: chip.flash_bytes,
    ram_bytes: chip.ram_bytes,
    ram_bank: 'Main',
    icache: chip.cpu === 'cortex-m7' && hw.icache,
    dcache: chip.cpu === 'cortex-m7' && hw.dcache,
  })
  if (hw.devices.length) s.notice = '已保留原有引脚和设备。请检查新芯片的复用、IRQ、DMA 和授权。'
}
function sleepPanel(hw: Hardware, c: Json) {
  const names = c.sleep_controllers as string[] | undefined
  const policy = hw.sleep_clocks
  if (!names?.length && !policy) return ''
  return panel(
    tr('空闲时钟'),
    stack(
      toggle(
        tr('管理睡眠时钟'),
        { manage_sleep: !!policy },
        'manage_sleep',
        tr('仅控制 WFI 期间的 APB 时钟。保留已分配设备和预算定时器。未启用时沿用复位配置。'),
        {
          render: true,
          onChange: (on) => {
            if (on) hw.sleep_clocks = { gate_unused: true, keep: [], gate: [] }
            else delete hw.sleep_clocks
          },
        },
      ),
      policy
        ? stack(
            toggle(
              tr('关闭未分配的睡眠时钟'),
              policy,
              'gate_unused',
              tr('仅涉及下列控制器。外部代码需要的时钟请手动保留。'),
              { render: true },
            ),
            grid(
              field(tr('额外保留'), policy, 'keep', { placeholder: 'USART1, SPI2' }),
              field(tr('明确关闭'), policy, 'gate', { placeholder: 'TIM3' }),
            ),
            note(tr('按实例名填写，多个用英文逗号分隔。') + ' ' + (names ?? []).join(' · ')),
          )
        : '',
    ),
  )
}
function clockPanel(hw: Hardware, c: Json) {
  const plugin = s.catalog.platforms?.find((p: Json) => p.family?.[c.clock_key ?? c.driver])
  if (!plugin) return ''
  const family = plugin.family[c.clock_key ?? c.driver]
  const plan = family.preset
  const active = hw.clock
  const choose = (pll: boolean) =>
    update(() => {
      hw.platform = plugin.id
      if (pll) {
        hw.clock = structuredClone(plan.clock)
        hw.cpu_hz = plan.cpu_hz
      } else {
        delete hw.clock
        hw.cpu_hz = c.clock_hz
      }
    })
  return panel(
    tr('静态时钟树'),
    stack(
      row(
        tag(plugin.id),
        tag(family.series),
        tag(active?.source ?? 'HSI'),
        tag(family.reference.includes(hw.mcu) ? tr('参考芯片') : tr('适配目标')),
      ),
      '<div class="note" id="clock-summary" aria-live="polite"></div>',
      active
        ? grid(
            ...['ahb_div', 'apb1_div', 'apb2_div', 'flash_wait_states', 'voltage_scale'].map((k) =>
              field(k, active, k, { type: 'number' }),
            ),
            ...(active.pll
              ? ['m', 'n', 'div'].map((k) => field('PLL ' + k, active.pll, k, { type: 'number', min: 1 }))
              : []),
            ...(active.hse_hz !== undefined
              ? [
                  field('HSE', active, 'hse_hz', { type: 'number', unit: 'Hz' }),
                  toggle('Bypass', active, 'bypass'),
                ]
              : []),
          )
        : '',
      row(
        btn(tr('打开时钟树'), () => s.navigate('clock'), { id: 'clock-tree', icon: 'time', kind: 'soft' }),
        btn(tr('恢复 HSI'), () => choose(false), {
          id: 'clock-reset',
          disabled: !active && hw.cpu_hz === c.clock_hz,
        }),
        plan
          ? btn(
              (plan.clock.pll ? 'PLL' : plan.clock.source) + ' · ' + plan.cpu_hz / 1000000 + ' MHz',
              () => choose(true),
              {
                id: 'clock-preset',
                kind: 'soft',
              },
            )
          : '',
        btn(
          'hardware.toml',
          async () => {
            s.rawFile = 'hardware'
            await s.navigate('toml')
          },
          { kind: 'quiet' },
        ),
      ),
      '<p class="muted">' + tr('以上为配置推算。请在上板前检查供电、时钟源和引脚。') + '</p>',
      hw.vendor
        ? note(
            'STM32Cube · ' + hw.vendor.api + ' · ' + hw.vendor.owner + ' · ' + hw.vendor.devices.join(', '),
          )
        : '',
    ),
    tag(plugin.vendor),
  )
}
function sdramPanel(hw: Hardware) {
  const plan = hw.sdram
  if (!plan)
    return panel(
      tr('外部 SDRAM'),
      note(tr('可按器件手册规划 FMC 时序。示例参数仅供试算，不分配链接空间或初始化引脚。')),
      add(tr('添加试算'), () =>
        update(() => {
          hw.sdram = {
            tolerance_ppm: 0,
            read_pipe: 0,
            read_burst: 0,
            bank: 1,
            width: 16,
            rows: 12,
            columns: 8,
            internal_banks: 4,
            cas: 2,
            divider: 2,
            max_clock_hz: 32000000,
            refresh_window_us: 64000,
            refresh_cycles: 4096,
            startup_us: 200,
            tmrd_clocks: 2,
            txsr_ns: 71,
            tras_ns: 45,
            trc_ns: 64,
            trfc_ns: 66,
            twr_ns: 14,
            trp_ns: 20,
            trcd_ns: 20,
          }
        }),
      ),
    )
  const fields: [string, string][] = [
    ['bank', 'FMC Bank'],
    ['width', tr('数据位宽')],
    ['rows', tr('行地址位')],
    ['columns', tr('列地址位')],
    ['internal_banks', tr('器件内部 Bank')],
    ['cas', tr('CAS 周期')],
    ['divider', tr('SDCLK 分频')],
    ['max_clock_hz', tr('最高时钟 Hz')],
    ['refresh_window_us', tr('刷新窗口 μs')],
    ['refresh_cycles', tr('窗口刷新次数')],
    ['startup_us', tr('上电等待 μs')],
    ['tmrd_clocks', tr('tMRD 周期')],
    ['txsr_ns', 'tXSR ns'],
    ['tras_ns', 'tRAS ns'],
    ['trc_ns', 'tRC ns'],
    ['trfc_ns', 'tRFC ns'],
    ['twr_ns', 'tWR ns'],
    ['trp_ns', 'tRP ns'],
    ['trcd_ns', 'tRCD ns'],
    ['read_pipe', tr('SDRAM 读流水级数')],
    ['read_burst', tr('突发读（0 或 1）')],
    ['tolerance_ppm', tr('器件时钟容差 ppm')],
  ]
  return panel(
    hw.devices.some((d) => d.name === 'FMC' && d.settings.init === 1)
      ? tr('外部 SDRAM · 启动配置')
      : tr('外部 SDRAM · 仅规划'),
    stack(
      note(
        tr(
          '请按器件手册填写。默认映射，单颗 SDR SDRAM。完整寄存器掩码可通过 ss port generate 导出。引脚和板级时序待验证。',
        ),
      ),
      '<div id="sdram-summary" class="note" aria-live="polite"></div>',
      grid(
        ...fields.map(([key, label]) =>
          field(label, plan, key, {
            type: 'number',
            min: ['tolerance_ppm', 'read_pipe', 'read_burst'].includes(key) ? 0 : 1,
          }),
        ),
      ),
      '<div id="fmc-pads" class="note" hidden></div>',
      fmcOwner(hw),
    ),
    del(
      () =>
        update(() => {
          delete hw.sdram
        }),
      tr('移除 SDRAM 试算'),
    ),
  )
}

export function memoryLimits(b: Json) {
  const summary = [
    tr('芯片标称 Flash') + ' ' + bytes(b.flash_nominal) + ' · ' + tr('当前上限') + ' ' + bytes(b.flash_limit),
    tr('MPU 分区后可用于内核的空间') + ' · Flash ' + bytes(b.kernel_flash) + ' · RAM ' + bytes(b.kernel_ram),
    tr('应用与对齐空隙') +
      ' · Flash ' +
      bytes(b.application_flash + b.padding_flash) +
      ' · RAM ' +
      bytes(b.application_ram + b.padding_ram),
    tr('异常栈已预留') + ' ' + bytes(b.exception_stack),
  ]
  if (b.frame_ram) summary.push(tr('长帧已计入内核 RAM') + ' ' + bytes(b.frame_ram))
  if (b.frame_sram4) summary.push('SRAM4 · frame_bytes ' + bytes(b.frame_sram4))
  return summary.join('　') + '　' + tr('这里显示链接上限，实际占用见构建报告。')
}

export function hardware() {
  const hw = model().hardware,
    c = profile(),
    sys = model().system
  const esp = String(c.driver).startsWith('esp32')
  const cpu =
    c.driver === 'esp32s3'
      ? 'Xtensa LX7'
      : String(c.cpu ?? '').replace('cortex-m', 'Cortex-M') + (c.fpu ? 'F' : '')
  const assigned = Object.keys(hw.pins).length
  const banks: Json[] = s.catalog.memory?.[hw.mcu] ?? []
  const selected = banks.find((v) => v.link === hw.ram_bank)
  const active = hw.devices.filter((d) => d.settings.init === 1).length
  const virtual = c.simulation_only
  const reference = c.cpu_reference
  const tiles = `<div class="overview-stats">${stat(virtual || esp ? tr('计时基准') : tr('主频'), hw.cpu_hz / 1e6 + ' MHz', reference ? tr('标称仿真时钟') : virtual ? 'CLINT' : esp ? 'XTAL · TIMG' : (hw.clock?.source ?? tr('参考复位时钟')))}${stat(virtual || reference ? tr('代码空间') : tr('可用 Flash'), bytes(hw.flash_bytes), hex(c.flash || 0))}${stat(esp ? tr('片内 DRAM') : tr('连续 RAM'), bytes(hw.ram_bytes), hex(selected?.base ?? c.ram ?? 0))}${esp ? stat(tr('指令 IRAM'), bytes(128 * 1024), '0x40380000') : stat(tr('外设实例'), String(hw.devices.length), `${active} ${tr('个启用 ·')} ${assigned} ${tr('个引脚')}`)}</div>`
  return stack(
    `<section class="board-banner"><div class="board-copy"><small>${tr('MCU 型号')}　/　${esc(c.driver?.toUpperCase())}</small><div class="part-title">${esc(hw.mcu)}</div>
    <div class="features">${[cpu, hw.package, c.mpu ? 'MPU' : c.cubemx_standard ? tr('MPU 未适配') : tr('无 MPU'), c.fpu ? 'FPU' : tr('软浮点')].map((x) => `<b>${esc(x)}</b>`).join('')}</div>
    <p>${esc(hw.board)}　·　${virtual || reference ? tr('仅限仿真') : tr('板级状态见移植检查')}</p></div><div class="chip-silhouette">${reference ? '<strong>' + esc(cpu) + '</strong>' : virtual ? '<strong>RV32 × 2</strong>' : packageDrawing(parseInt(hw.package.replace(/\D/g, '')) || 64)}</div></section>`,
    tiles,
    selected?.ccm_alias
      ? note(
          'CCM · ' +
            hex(selected.ccm_alias) +
            ' · ' +
            bytes(selected.ccm_bytes) +
            ' · ' +
            tr('连续 RAM 已包含 CCM 别名。请勿把直接地址区重复加入链接脚本。'),
        )
      : '',
    c.cubemx_standard && c.protected
      ? note(tr('本适配仅提供处理器、MPU 和专用预算定时器。引脚仅供参考，未开放 Protected 外设。'))
      : '',
    c.protected_small_overflow
      ? note(
          tr(
            '此芯片有 MPU 和预算定时器。32 KiB Flash 装不下当前 Protected 示例，自定义镜像须单独链接和复核。',
          ),
          'warn',
        )
      : '',
    esp
      ? note(
          tr(
            '实验 Standard · 可信静态线程。ELF 与 HEX 装入片内 RAM，BIN 用于 ROM 仿真。无线、外部引脚和上板操作未启用。',
          ),
          'warn',
        )
      : '',
    reference ? note(tr('CPU 参考目标 ·') + ' ' + c.simulation + ' · ' + c.simulation_scope, 'warn') : '',
    virtual ? note(tr('双核 QEMU virt · 仅供 CPU、核间中断和共享内存验证。使用 QEMU 测试。')) : '',
    `<div class="split equal">${panel(
      tr('目标与板卡'),
      stack(
        grid(field(tr('工程标识'), sys, 'name'), field(tr('PCB 名称'), hw, 'board')),
        grid(
          field(tr('MCU 型号'), hw, 'mcu', {
            choices: [...(c.cubemx_standard ? [hw.mcu] : []), ...s.catalog.profiles.map((p: Json) => p.mcu)],
            render: true,
            onChange: mcuSwap,
          }),
          field(tr('封装'), hw, 'package', { disabled: true }),
        ),
        field(virtual ? tr('CLINT 频率') : esp ? tr('参考晶振') : tr('CPU 时钟'), hw, 'cpu_hz', {
          unit: 'Hz',
          disabled: c.experimental || c.cubemx_standard,
        }),
        grid(
          field(virtual || reference ? tr('代码区上限') : tr('Flash 上限'), hw, 'flash_bytes', {
            unit: 'B',
            disabled: c.experimental,
          }),
          field(esp ? tr('DRAM 上限') : tr('RAM 上限'), hw, 'ram_bytes', {
            unit: 'B',
            disabled: c.experimental,
          }),
        ),
        hw.flash_offset_bytes === undefined ? '' : note(
          tr('应用起始地址') + ' ' + hex(c.flash + hw.flash_offset_bytes) +
          ' · ' + tr('启动程序保留') + ' ' + bytes(hw.flash_offset_bytes) +
          ' · ' + tr('请使用板级升级器')
        ),
        '<div class="note" id="memory-limits" hidden></div>',
      ),
      tag('hardware.toml'),
    )}
    ${stack(
      panel(
        tr('平台能力'),
        `<dl class="facts">${[
          [tr('编译目标'), c.target ?? tr('见移植检查')],
          [tr('核心数'), c.cores],
          [tr('外部 IRQ'), c.irq_count],
          [tr('仿真平台'), c.simulation ?? tr('无')],
          ['Protected', c.protected ? tr('可选择') : tr('不支持')],
          ...(c.budget_timer
            ? [[tr('预算比较源'), c.budget_timer[0] + ' CH1 · IRQ ' + c.budget_timer[1]]]
            : []),
        ]
          .map(([key, value]) => `<dt>${esc(key)}</dt><dd>${esc(value)}</dd>`)
          .join('')}</dl>`,
        btn(
          tr('检查移植'),
          async () => {
            await s.command('port-check')
            document.querySelector('[data-id=port-review]')?.scrollIntoView({ block: 'nearest' })
          },
          { id: 'port-check' },
        ),
      ),
      esp
        ? panel(
            c.cores === 2 ? tr('双核静态分配') : tr('单核调度'),
            stack(
              note(
                c.cores === 2
                  ? tr('应用固定在 CPU 0 或 1。两核使用独立时钟中断和异常栈，通过队列或固定缓冲区直连。')
                  : tr('RV32IMC 使用 TIMG0。应用内可用线程通知，尚未开放跨应用端口。'),
              ),
              row(
                btn(tr('查看线程分配'), () => s.navigate('apps'), { icon: 'next' }),
                btn(tr('构建与仿真'), () => s.navigate('build'), { icon: 'run', kind: 'soft' }),
              ),
            ),
          )
        : reference
          ? panel(
              tr('执行环境'),
              stack(
                note(tr('只提供处理器、异常和 SysTick 验证。未分配实板引脚和外设。')),
                row(
                  tag(c.simulation),
                  btn(tr('查看仿真'), () => s.navigate('debug'), { icon: 'run', kind: 'soft' }),
                ),
              ),
            )
          : virtual
            ? panel(
                tr('核间通信'),
                note(tr('每个应用静态绑定 CPU 0 或 1，使用直接队列或固定缓冲池。核间通知由 CLINT 触发。')),
              )
            : panel(
                tr('硬件连接'),
                stack(
                  `<p class="muted">${tr('按原理图核对引脚、复用功能、DMA 和总线。只有显式启用的实例才会初始化。')}</p>`,
                  row(
                    btn(tr('编辑引脚与外设'), () => s.navigate('pcb'), {
                      icon: 'circuit',
                      kind: 'soft',
                    }),
                    btn(tr('导入 IOC'), pickIoc, { icon: 'download' }),
                  ),
                ),
              ),
    )}</div>`,
    clockPanel(hw, c),
    sleepPanel(hw, c),
    s.portCheck ? portReview(s.portCheck) : '',
    c.cpu === 'cortex-m7'
      ? panel(
          tr('片内存储与一级缓存'),
          stack(
            grid(
              field(tr('链接 RAM'), hw, 'ram_bank', {
                choices: banks.filter((b) => b.link).map((b) => b.link),
                render: true,
                onChange: (v) => {
                  hw.ram_bytes = banks.find((b) => b.link === v)?.capacity ?? c.ram_bytes
                },
              }),
              `<p class="muted">${tr('Main 使用 AXI SRAM。DTCM 不允许串口 DMA。')}</p>`,
            ),
            table(
              [tr('存储区'), tr('域'), tr('起点'), tr('容量'), 'DMA1/2', 'MDMA', 'BDMA'],
              banks.map((b) => [
                esc(b.name),
                'D' + b.domain,
                hex(b.base),
                bytes(b.capacity),
                ...[b.dma12, b.mdma, b.bdma].map((v) => (b.reserved ? tr('保留') : v ? tr('可达') : '—')),
              ]),
            ),
            grid(
              toggle(tr('指令缓存'), hw, 'icache', tr('冷启动时使 ICache 失效并开启')),
              toggle(tr('数据缓存'), hw, 'dcache', tr('DCache 按组和路初始化，DMA 独占完整缓存行')),
            ),
            note(tr('M7 仿真采用独立地址映射，跳过缓存初始化。DMA 和缓存一致性仍需实板复核。')),
          ),
        )
      : '',
    c.driver === 'h743' || hw.sdram ? sdramPanel(hw) : '',
    virtual ? '' : note(tr('封装图仅示意器件外形。参考配置不包含已确认的实际 PCB 接线。')),
  )
}

async function pickIoc() {
  if (s.dirty) {
    info(tr('请先保存修改，再导入 IOC。'))
    return
  }
  const result = await request<Json | null>('ioc')
  if (!result) return
  if (s.dirty || s.revision !== result.revision) throw new Error(tr('配置与磁盘版本不同。重新载入后再预览。'))
  s.iocBoard = boardOptions()
  s.iocPrefer = ''
  s.iocChoice = JSON.stringify({ ...s.iocBoard, prefer: '' })
  s.ioc = result
  await s.navigate('pcb')
}
function importPreview(ioc: Json) {
  const h = ioc.hardware as Hardware
  const messages = [...ioc.conflicts, ...ioc.warnings]
    .map((v: string, i: number) => note(v, i < ioc.conflicts.length ? 'warn' : ''))
    .join('')
  const stale = s.iocChoice !== JSON.stringify({ ...s.iocBoard, prefer: s.iocPrefer })
  const cell = (value: unknown) => '<code>' + esc(value === null ? '—' : JSON.stringify(value)) + '</code>'
  return panel(
    tr('IOC 导入预览'),
    stack(
      row(
        tag(h.mcu),
        tag(`${Object.keys(h.pins).length} ${tr('个引脚')}`),
        tag(`${h.devices.length} ${tr('个设备')}`),
        tag(`${Object.keys(ioc.interrupts).length} ${tr('个 IRQ')}`),
      ),
      messages,
      row(
        tag(ioc.has_baseline ? tr('已核对上次导入') : tr('首次导入')),
        tag(ioc.clock_review.status),
        tag(ioc.source_sha256.slice(0, 12)),
      ),
      table(
        [tr('属性'), tr('上次导入'), tr('当前配置'), tr('文件值'), tr('处理方式')],
        ioc.changes.map((v: Json) => [
          esc(v.field),
          cell(v.base),
          cell(v.current),
          cell(v.incoming),
          esc(v.resolution),
        ]),
        tr('没有差异'),
      ),
      grid(
        field(tr('双方都修改的字段'), s, 'iocPrefer', {
          choices: ['', 'local', 'ioc'],
          local: true,
          render: true,
          choiceLabels: { '': tr('保留冲突'), local: tr('保留本地值'), ioc: tr('采用文件值') },
        }),
        toggle(tr('保留本地时钟'), s.iocBoard, 'keep_clock', '', { local: true, render: true }),
      ),
      `<details data-id="reimport-board" class="desk-detail" ${ioc.clock_review.status === 'unsupported' ? 'open' : ''}>
        <summary>${tr('晶振与供电条件')}</summary>
        ${grid(...boardInputs(s.iocBoard))}
        ${note(tr('只填写已核实的板级信息。未声明的信息不会自动当作实测值。'))}
      </details>`,
      stale ? note(tr('请先重新比较。'), 'warn') : '',
      `<details><summary>${tr('查看建议的 hardware.toml')}</summary><pre>${esc(ioc.hardware_toml)}</pre></details>`,
      `<details><summary>${tr('未映射字段 ·')} ${ioc.unknown.length}</summary>${table(
        [tr('行'), tr('属性'), tr('原值'), tr('说明')],
        ioc.unknown.map((v: Json) => [esc(v.line), esc(v.key), esc(v.value), esc(v.reason)]),
      )}</details>`,
      `<details><summary>${tr('时钟、IRQ 和 DMA 意图')}</summary><pre>${esc(JSON.stringify({ clocks: ioc.requested_clocks, irq: ioc.interrupts, dma: ioc.dma }, null, 2))}</pre></details>`,
      row(
        btn(tr('重新比较'), () => s.command('ioc-review'), { id: 'ioc-review', disabled: s.dirty }),
        btn(tr('写入硬件配置'), () => s.command('ioc-apply'), {
          id: 'ioc-apply',
          kind: 'primary',
          disabled: s.dirty || stale || !ioc.can_apply,
        }),
        btn(tr('取消'), () => {
          s.ioc = null
          s.render()
        }),
      ),
    ),
    tag(tr('尚未写入'), 'amber'),
  )
}

function bindingPanel(hw: Hardware) {
  const devices = hw.devices.map((d) => d.name)
  const rows = Object.entries(hw.bindings ?? {})
  if (!devices.length && !rows.length) return ''
  function addBinding() {
    const name = s.bindingName.trim()
    if (
      !/^[A-Za-z][A-Za-z0-9_]*$/.test(name) ||
      !devices.includes(s.bindingDevice) ||
      Object.hasOwn(hw.bindings ?? {}, name)
    ) {
      info(tr('请使用新的逻辑名称并选择实例。'))
      return
    }
    update(() => {
      hw.bindings = { ...hw.bindings, [name]: s.bindingDevice }
      s.bindingName = s.bindingDevice = ''
    })
  }
  return panel(
    tr('逻辑设备'),
    stack(
      rows.length
        ? table(
            [tr('应用名称'), tr('所属实例'), tr('操作')],
            rows.map(([name]) => [
              tag(name),
              input(hw.bindings!, name, { choices: devices }),
              del(() =>
                update(() => {
                  delete hw.bindings![name]
                  if (!Object.keys(hw.bindings!).length) delete hw.bindings
                }),
              ),
            ]),
          )
        : '',
      row(
        input(s, 'bindingName', { local: true, placeholder: 'display', title: tr('逻辑名称') }),
        input(s, 'bindingDevice', {
          local: true,
          choices: ['', ...devices],
          placeholder: tr('选择实例'),
        }),
        btn(tr('添加绑定'), addBinding, { kind: 'soft', id: 'binding-add' }),
      ),
    ),
    tag('hardware.toml'),
  )
}
function addDevice() {
  const hw = model().hardware
  const name = s.newDevice
  if (!name || hw.devices.some((d) => d.name === name)) {
    info(tr('请选择未添加的实例。'))
    return
  }
  const db = s.catalog.devices[hw.mcu]?.[name]
  update(() => {
    const settings: Record<string, number> = { init: 0 }
    if (/^(US?ART|LPUART)\d+$/.test(name)) settings.baud = 115200
    if (/^SPI\d+$/.test(name)) settings.mode = 0
    if (name === 'DMA2D') {
      settings.width = 128
      settings.height = 64
    }
    if (name === 'ADC3' && reference(name)) settings.vrefint = 1
    if (['DAC3', 'DAC4'].includes(name)) settings.internal_mask = 1
    if (name === 'I2C1' || name === 'I2C2') settings.bus_clear = 0
    if (name === 'TIM1' || name === 'TIM2') settings.period_us = 1000
    if (/^(FD)?CAN\d+$/.test(name)) {
      settings.external = 0
      settings.tx_mode = 0
    }
    if (/^FDCAN\d+$/.test(name)) settings.rx_id = 0x123
    hw.devices.push({
      name,
      irq:
        db?.irq < 65535 &&
        !name.startsWith('DAC') &&
        !name.startsWith('TIM') &&
        !['WWDG', 'IWDG', 'RTC', 'FLASH', 'DMA2D'].includes(name)
          ? db.irq
          : null,
      dma: null,
      pins: [],
      settings,
    })
    s.newDevice = ''
  })
}
function releasePin(hw: Hardware, pin: string) {
  delete hw.pins[pin]
  if (hw.remap) hw.remap = hw.remap.filter((p) => p !== pin)
  if (!hw.remap?.length) delete hw.remap
}
function remapControl(hw: Hardware, pin: string) {
  if (!['c031', 'c071', 'g071'].includes(profile().driver) || !['PA9', 'PA10'].includes(pin)) return ''
  const physical = pin === 'PA9' ? 'PA11' : 'PA12'
  const fixed = /^(TSSOP20|UFQFPN28)/.test(hw.package)
  const enabled = !!hw.remap?.includes(pin)
  return fixed
    ? note(pin + ' → ' + physical + ' · ' + tr('封装固定'))
    : toggle(pin + ' → ' + physical, { enabled }, 'enabled', tr('复用物理脚位'), {
        render: true,
        onChange(checked: boolean) {
          const rest = (hw.remap ?? []).filter((p) => p !== pin)
          if (checked) rest.push(pin)
          if (rest.length) hw.remap = rest.sort()
          else delete hw.remap
        },
      })
}
function removeDevice(d: Device) {
  const hw = model().hardware
  update(() => {
    hw.devices.splice(hw.devices.indexOf(d), 1)
    for (const pad of d.pins) releasePin(hw, pad)
  })
}
function deviceCard(d: Device) {
  const hw = model().hardware,
    db = s.catalog.devices[hw.mcu]?.[d.name]
  const gpio = d.name.startsWith('GPIO')
  const timer = ['TIM1', 'TIM2'].includes(d.name)
  const sd = ['SDIO', 'SDMMC1', 'SDMMC2'].includes(d.name)
  const internal = timer && d.settings.internal_pwm === 1
  const available = profile().gpio?.[d.name.charCodeAt(4) - 65] ?? 0
  const choices: Record<string, string> = gpio
    ? Object.fromEntries(
        Array.from({ length: 16 }, (_, i) => ['P' + d.name.slice(-1) + i, 'GPIO_Output']).filter(
          ([pin], i) => available & (1 << i) || d.pins.includes(pin) || pin === 'PA13' || pin === 'PA14',
        ),
      )
    : (db?.pins ?? {})
  const groups: [number, string[]][] | undefined =
    profile().driver === 'f103' ? s.catalog.adapters?.f103?.afio?.[d.name] : undefined
  const possible = groups?.filter(([, pins]) => d.pins.every((pin) => pins.includes(pin)))
  const groupList = possible
    ?.map(([, pins]) => pins.filter((pin) => pin in choices).join(' / '))
    .filter(Boolean)
  const signals = Object.entries(choices)
    .map(([pin, signal]) => {
      const active = d.pins.includes(pin),
        assigned = Object.hasOwn(hw.pins, pin) && !active
      const choices = gpio
        ? ['GPIO_Input', 'GPIO_Output']
        : [signal, ...Object.keys(db?.alternatives?.[pin] ?? {})]
      const describe = (role: string) => {
        const af = db?.alternatives?.[pin]?.[role] ?? db?.pin_af?.[pin] ?? db?.af
        return Number.isInteger(af) &&
          profile().driver !== 'f103' &&
          !(d.name.startsWith('SPI') && role.endsWith('_CS') && d.settings.hw_cs !== 1) &&
          !d.name.startsWith('ADC') &&
          !d.name.startsWith('DAC')
          ? role + ' · AF' + af
          : role
      }
      const labels = Object.fromEntries(
        choices.map((role) => [role, gpio ? role : describe(role).slice(d.name.length + 1)]),
      )
      const desc =
        choices.length === 1
          ? describe(signal)
          : choices.map((role) => role.slice(d.name.length + 1)).join(' / ')
      const selector =
        active && choices.length > 1
          ? input(hw.pins, pin, { choices, choiceLabels: labels, render: true })
          : ''
      const excluded = !!possible && !possible.some(([, pins]) => pins.includes(pin))
      const reserved = pin === 'PA13' || pin === 'PA14'
      const switchPad = () =>
        update(() => {
          if (active) {
            d.pins.splice(d.pins.indexOf(pin), 1)
            releasePin(hw, pin)
          } else {
            d.pins.push(pin)
            hw.pins[pin] = signal
          }
          if (db?.adc) {
            const ch = signal.match(/_INP?(\d+)$/)?.[1]
            if (active && ch != null) delete d.settings['sample_ch' + ch]
            refreshRanks(d, db)
          }
        })
      return `<div class="pin ${active ? 'selected' : ''}">${btn(pin, switchPad, { kind: 'small mono', disabled: assigned || ((reserved || internal || excluded) && !active), title: reserved ? pin + ' · ' + tr('SWD 保留') : assigned ? pin + ' · ' + tr('其他实例已占用') : internal ? pin + tr('，内部比较模式不连接引脚') : excluded ? pin + ' · ' + tr('与 AFIO 组冲突') : pin })}
      ${selector || `<span>${esc(reserved ? 'SWD' : assigned || (active && hw.pins[pin] !== signal) ? hw.pins[pin] : gpio ? 'GPIO' : desc)}</span>`}</div>`
    })
    .join('')
  const toggleInit = toggle(tr('启动时初始化'), { enabled: d.settings.init === 1 }, 'enabled', '', {
    onChange: (v: boolean) => {
      d.settings.init = v ? 1 : 0
      if (v && /^(FD)?CAN\d+$/.test(d.name)) {
        d.settings.tx_mode ??= 0
      }
      if (v && db?.adc?.scan_required) d.settings.scan = 1
      if (!v) {
        d.dma = null
        for (const k of Object.keys(d.settings))
          if (k.startsWith('dma_') || ['event_irq', 'idle', 'scan'].includes(k)) delete d.settings[k]
        delete d.settings.rx_irq
        delete d.settings.stepped
      }
    },
    render: true,
  })
  const { special, controls } = deviceOptions(d, db)
  if (d.name === 'FLASH')
    for (const k of ['write_start', 'write_bytes', 'vdd_min_mv', 'maintenance']) special.add(k)
  const fields = [
    field(tr('IRQ 编号'), d, 'irq', { type: 'nullable', disabled: d.name === 'DMA2D' }),
    ...Object.keys(d.settings)
      .filter((k) => !special.has(k))
      .map((k) => field(k, d.settings, k)),
  ]
  if (db?.dma)
    fields.push(
      field(tr('DMA 路由'), d, 'dma', {
        type: 'optional',
        choices: ['', db.dma],
        render: true,
        disabled: !d.dma && (d.settings.init !== 1 || hasDma(d)),
      }),
    )
  return panel(
    d.name,
    stack(
      grid(...fields),
      ...d.pins.map((pin) => remapControl(hw, pin)),
      ...controls,
      d.name === 'FLASH' ? dataPartition(d) : '',
      sd || d.name === 'QUADSPI' ? blockOptions(d) : '',
      timer
        ? toggle(
            tr('仅内部 PWM 比较'),
            { internalPwm: internal },
            'internalPwm',
            internal
              ? tr('计数器初始暂停，周期上限 2 到 65535 µs。启停、配置、复位各需独占权限。')
              : tr('先开启初始化并取消该定时器的引脚分配。内部比较不会驱动输出引脚。'),
            {
              disabled: !internal && (d.settings.init !== 1 || d.pins.length > 0),
              onChange: (enabled: boolean) => {
                d.settings.internal_pwm = enabled ? 1 : 0
              },
              render: true,
            },
          )
        : '',
      reference(d.name)
        ? toggle(
            tr('内部参考电压 VREFINT'),
            { vrefintEnabled: d.settings.vrefint === 1 },
            'vrefintEnabled',
            tr('无需外部引脚。读取通道') + ' ' + db.adc.vref + tr('，需在资源权限中授予该通道读权限。'),
            {
              disabled: db.adc.shared && d.settings.vbat === 1 && d.settings.vrefint !== 1,
              onChange: (enabled: boolean) => {
                d.settings.vrefint = enabled ? 1 : 0
                refreshRanks(d, db)
              },
              render: true,
            },
          )
        : '',
      groupList && groupList.length > 0
        ? note(tr('可用 AFIO 组合') + ' · ' + [...new Set(groupList)].join(' | '))
        : groupList
          ? note(tr('与 AFIO 组冲突'), 'warn')
          : '',
      signals ? `<div class="pin-grid">${signals}</div>` : '',
    ),
    tools(
      toggleInit,
      del(() => removeDevice(d), tr('删除外设')),
    ),
    '',
    'device-card',
  )
}
export function pcb() {
  const h = model().hardware,
    db = s.catalog.devices[h.mcu] ?? {}
  const names = [
    ...Object.keys(db),
    ...(profile().gpio ?? []).flatMap((mask: number, i: number) =>
      mask ? ['GPIO' + String.fromCharCode(65 + i)] : [],
    ),
  ].filter((name) => !h.devices.some((d) => d.name === name))
  const pins = Object.entries(h.pins)
  if (profile().cpu_reference && !pins.length && !h.devices.length && !s.ioc)
    return panel(
      tr('CPU 参考目标'),
      stack(
        note(tr('当前仿真目标不接受板级引脚或外设绑定。')),
        btn(tr('查看目标配置'), () => s.navigate('hardware'), { icon: 'circuit' }),
      ),
      tag(h.mcu),
    )
  if (profile().experimental && !pins.length && !h.devices.length && !s.ioc) {
    return panel(
      tr('仿真外设'),
      stack(
        note(
          profile().simulation_only
            ? tr('本机型使用模拟机 CLINT 和调试终端。')
            : tr('裸机示例只操作系统定时器、中断控制器及仿真诊断串口。板级引脚、复用和无线组件尚未适配。'),
        ),
        btn(tr('查看目标配置'), () => s.navigate('hardware'), { icon: 'circuit' }),
      ),
      tag(h.mcu),
    )
  }
  return stack(
    s.ioc ? importPreview(s.ioc) : '',
    panel(
      tr('引脚分配'),
      table(
        [tr('引脚'), tr('信号'), tr('所属实例'), tr('状态')],
        pins.map(([pad, v]) => {
          const dev = h.devices.find((d) => d.pins.includes(pad))
          return [
            tag(pad),
            esc(v),
            esc(dev?.name ?? tr('未分配')),
            dev?.settings.init === 1 ? tag(tr('已启用'), 'green') : tag(tr('未启用')),
          ]
        }),
        tr('暂未分配引脚。可导入 STM32CubeMX 的 IOC 或逐个添加实例。'),
      ),
      btn(tr('导入 IOC'), pickIoc, { kind: 'soft', icon: 'download', id: 'import-ioc' }),
    ),
    heading(
      tr('外设实例'),
      tr('按设备核对复用。点击引脚可分配或释放。'),
      tools(
        input(s, 'newDevice', {
          local: true,
          choices: ['', ...names],
          placeholder: tr('选择实例'),
        }),
        add(tr('添加实例'), addDevice),
      ),
    ),
    '<div id="dma-plan"></div>',
    bindingPanel(h),
    ...h.devices.map(deviceCard),
    panel(
      tr('外部器件与连接注解'),
      stack(
        table(
          [tr('键'), tr('描述'), ''],
          Object.keys(h.external).map((k) => [
            esc(k),
            input(h.external, k, { type: 'text' }),
            del(() =>
              update(() => {
                delete h.external[k]
              }),
            ),
          ]),
        ),
        row(
          input(s, 'newExternal', { local: true, placeholder: tr('如 sensor.cs') }),
          add(tr('添加注解'), () => {
            const key = s.newExternal.trim()
            if (!key || key in h.external) {
              info(tr('请选择新的注解键名。'))
              return
            }
            update(() => {
              h.external[key] = ''
              s.newExternal = ''
            })
          }),
        ),
      ),
    ),
    note(tr('PA13 和 PA14 保留给调试口。未启用的设备只保留资源描述。外设初始化和中断所有权须在接板前核实。')),
  )
}

function defaults() {
  const sys = model().system
  const chip = profile()
  if (!chip.protected) {
    info(tr('此目标缺少 Protected 所需的平台能力。'))
    return
  }
  update(() => {
    sys.mode = 'Protected'
    Object.assign(sys.kernel, {
      mpu: true,
      recovery: true,
      enforce_permissions: true,
      cycle_trace: false,
      schedule_trace: false,
      job_trace: false,
    })
    Object.assign(sys.build, { opt: '0', lto: false, lean: true, impact: true })
    if (!sys.kernel.frame_ticks && !sys.windows.length) {
      sys.kernel.frame_ticks = 20 * sys.apps.length
      sys.windows = sys.apps.map((a, i) => ({ app: a.name, start_ticks: i * 20, length_ticks: 20 }))
    }
    for (const app of sys.apps) {
      // Only fill unset values. Never shrink an existing partition or stack.
      const compact = chip.ram_bytes <= 32768 || chip.protected_template === 'protected_small'
      if (!app.ram_bytes) app.ram_bytes = compact ? 4096 : 16384
      if (!app.flash_bytes) app.flash_bytes = compact ? 4096 : 65536
      if (!app.budget_ticks) {
        app.budget_ticks = 16
        app.replenish_ticks = sys.kernel.frame_ticks
      }
      for (const t of app.threads) {
        if (!t.budget_ticks) {
          t.budget_ticks = Math.max(1, Math.floor(16 / app.threads.length))
          t.replenish_ticks = sys.kernel.frame_ticks
        }
        if (!t.deadline_ticks) t.deadline_ticks = t.period_ticks || sys.kernel.frame_ticks
      }
    }
    s.notice = '已为缺失项填入开发起点。请复查分区、预算和时限。不会推测 WCET 或中断上界。'
  })
}
const latencyFields = () =>
  [
    ['min_cpu_hz', tr('最低 CPU 频率'), 'Hz'],
    ['stop_limit_ns', tr('停止延迟上限'), 'ns'],
    ['max_intervals_per_budget', tr('每个预算周期最多执行段数'), tr('段')],
    ['delivery_cycles', tr('定时器传递')],
    ['masked_cycles', tr('中断屏蔽')],
    ['higher_irq_cycles', tr('高优先级中断累计')],
    ['exception_cycles', tr('异常入口与返回')],
    ['tick_body_cycles', tr('节拍处理')],
    ['dispatch_cycles', tr('调度与切换')],
    ['fpu_cycles', tr('浮点保存与恢复')],
    ['mpu_cycles', tr('MPU 重配置')],
    ['memory_cycles', tr('存储等待与缓存')],
    ['contention_cycles', tr('总线和资源争用')],
  ] as const

function latencyPanel(k: Json, experimental: boolean) {
  if (!k.latency)
    return experimental
      ? ''
      : panel(
          tr('停止延迟假设'),
          note(tr('可为周期节拍声明运行频率和各段耗时上界。未声明时，停止延迟保持未知。')),
          btn(
            tr('添加假设'),
            () =>
              update(() => {
                k.latency = Object.fromEntries(latencyFields().map(([key]) => [key, 0]))
              }),
            { id: 'latency-add', icon: 'new', disabled: !!k.tickless },
          ),
        )
  return panel(
    tr('停止延迟假设'),
    stack(
      note(
        tr(
          '所有数值均为工程假设。新建时的零值只是占位，请逐项核定。必填路径不能为零，停用的路径和确认为零的附加延迟可填零。',
        ),
        'warn',
      ),
      grid(
        ...latencyFields().map(([key, title, unit]) =>
          field(title, k.latency, key, {
            type: 'number',
            unit: unit ?? tr('周期'),
            title: title + ' · ' + key,
          }),
        ),
      ),
      row(
        btn(tr('查看实时性验证'), () => s.navigate('verify'), { icon: 'time', kind: 'soft' }),
        btn(
          tr('移除假设'),
          () =>
            update(() => {
              delete k.latency
            }),
          { id: 'latency-remove', icon: 'trash' },
        ),
      ),
    ),
    tag('kernel.latency'),
  )
}

function traceSelector(k: Json) {
  const modes = ['cycle_trace', 'schedule_trace', 'job_trace', 'budget_trace']
  const chosen = modes.filter((key) => k[key])
  const value = chosen.length > 1 ? 'conflict' : (chosen[0] ?? 'off')
  const hw = model().hardware
  const physical =
    ['f407', 'g474', 'h743'].includes(profile().driver) &&
    !hw.dcache &&
    hw.ram_bank === 'Main' &&
    k.mpu &&
    !k.tickless
  const supported = physical && !protectedMode()
  const budget = s.catalog.schema?.system?.definitions?.Kernel?.properties?.budget_trace?.type === 'boolean'
  const options = ['off']
  if (physical && protectedMode() && budget) options.push('budget_trace')
  if (supported) {
    options.push('cycle_trace')
    if (k.frame_ticks) {
      options.push('schedule_trace')
      if (
        !k.recovery &&
        model().system.apps.every((a) => !a.dynamic && a.threads.every((t) => t.period_ticks > 0))
      ) {
        options.push('job_trace')
      }
    }
  }
  const labels: Record<string, string> = {
    off: tr('关闭'),
    conflict: tr('采样选项冲突'),
    cycle_trace: tr('DWT 周期采样'),
    schedule_trace: tr('逐节拍调度记录'),
    job_trace: tr('周期任务执行记录'),
    budget_trace: tr('TIM5 预算观测'),
  }
  const details: Record<string, string> = {
    budget_trace: tr(
      'TIM5 记录连续 512 个计费区间和 SVC、PendSV 等屏蔽段，额外占 16,480 B 内核 RAM。用 SWD 读取，实测值不能替代 WCET。仿真将返回 SS512。',
    ),
    off: protectedMode()
      ? budget
        ? tr('预算观测仅限 F407、G474 和 H743 的 Protected 实板，需使用主 SRAM 并关闭数据缓存。')
        : tr('当前 CLI 未提供预算观测配置。')
      : tr(
          '采样功能仅适用于 F407、G474 和 H743 的 Standard 工程，需启用 MPU 和固定节拍，使用主 SRAM 并关闭数据缓存。',
        ),
    cycle_trace: tr('采集系统调用、调度和重启等区间，每项最多 32 次。仿真不采集。'),
    schedule_trace: tr('记录前 1024 个节拍的计费、超期和分派，内核预留 28,704 B。'),
    job_trace: tr('实板记录前 64 次周期任务完成，包含抢占和中断。内核预留 2,848 B，每个线程另需 44 B。'),
  }
  return `<details class="disclosure" data-id="kernel-tracing" ${value !== 'off' ? 'open' : ''}><summary>${tr('采样与调度记录')}</summary>${stack(
    field(tr('记录类型'), { traceMode: value }, 'traceMode', {
      choices: options,
      choiceLabels: labels,
      disabled: value === 'off' && options.length === 1,
      render: true,
      onChange: (next: string) => {
        for (const key of modes) {
          if (key === next) k[key] = true
          else if (k[key]) k[key] = false
        }
      },
    }),
    options.includes(value)
      ? note(details[value])
      : note(tr('当前设置无法采样，请关闭记录或检查工程配置。'), 'warn'),
    supported && !options.includes('job_trace')
      ? note(tr('任务记录还需主帧和静态周期线程，并需关闭故障恢复。'))
      : '',
  )}</details>`
}

export function kernel() {
  const sys = model().system,
    k = sys.kernel,
    p = protectedMode()
  const experimental = profile().experimental
  const lock = { disabled: p || experimental }
  return stack(
    panel(
      tr('系统模式'),
      stack(
        `<div class="modes">${btn(
          'Standard',
          () =>
            update(() => {
              sys.mode = 'Standard'
              if (k.budget_trace) k.budget_trace = false
            }),
          { kind: !p ? 'selected' : '', id: 'standard' },
        )}${btn('Protected', defaults, { kind: p ? 'selected' : '', id: 'protected', disabled: !profile().protected })}</div>`,
        !profile().protected ? note(tr('此目标缺少 Protected 所需的平台能力。'), 'warn') : '',
        p
          ? note(
              tr(
                'Protected 强制启用 MPU、权限检查、故障恢复、固定窗口、静态资源、O0、Lean 和影响分析。构建后可逐项查看验证结果。',
              ),
            )
          : experimental
            ? note(
                tr(
                  '实验目标仅支持可信静态线程、时间片、睡眠、通知、预算和固定窗口。双核可添加直接队列和固定缓冲区。',
                ),
              )
            : note(
                tr(
                  '默认静态分配。可按需要启用隔离、预算、动态配额和形式化检查。切换回 Standard 后保留可选保护设置。',
                ),
              ),
      ),
      tag('system.toml'),
    ),
    `<div class="split equal">${panel(
      tr('调度器'),
      stack(
        grid(
          field(tr('系统节拍'), k, 'tick_hz', { unit: 'Hz' }),
          field(tr('同级时间片'), k, 'quantum_ticks', { unit: 'tick' }),
        ),
        toggle(tr('空闲节拍抑制'), k, 'tickless', tr('只在可预知的下一事件前抑制节拍'), {
          render: true,
          disabled: experimental && !k.tickless,
        }),
        /^STM32(F103|F407|G474|H743)/.test(model().hardware.mcu) || k.compact_stack
          ? toggle(
              tr('优先使用精简异常栈'),
              k,
              'compact_stack',
              tr('简单静态工程预留 1,536 B。启用更多功能时自动恢复常规大小。'),
              { disabled: !k.compact_stack && (p || k.mpu || experimental) },
            )
          : '',
        traceSelector(k),
        btn(tr('编辑时间窗口'), () => s.navigate('timing'), { icon: 'time', kind: 'soft' }),
      ),
    )}${panel(
      tr('隔离与恢复'),
      stack(
        toggle(tr('MPU 内存保护'), k, 'mpu', tr('启用应用独立链接与非特权运行'), {
          render: true,
          disabled: p || !profile().mpu,
        }),
        toggle(
          tr('权限强制检查'),
          k,
          'enforce_permissions',
          tr('设备、应用控制与端口'),
          k.enforce_permissions && !p ? {} : lock,
        ),
        toggle(tr('故障恢复'), k, 'recovery', tr('允许按应用设置故障响应'), k.recovery && !p ? {} : lock),
        btn(tr('编辑分区与授权'), () => s.navigate('permissions'), { icon: 'lock', kind: 'soft' }),
      ),
    )}</div>`,
    panel(
      tr('分析假设'),
      grid(
        field(tr('每帧 IRQ 上界'), k, 'irq_bound_ticks', { type: 'nullable', unit: 'tick' }),
        field(tr('每帧内核及恢复开销'), k, 'overhead_ticks', { type: 'nullable', unit: 'tick' }),
      ),
      '',
      tr('未提供时分析返回 unknown。输入假设不等同于实测或证明。'),
    ),
    latencyPanel(k, experimental),
  )
}
