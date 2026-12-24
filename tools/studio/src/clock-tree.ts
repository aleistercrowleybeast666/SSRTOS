import { Json } from './api'
import { tr } from './locale'
import { state as s, model, profile, update, info } from './state'
import { btn, esc, field, grid, note, panel, row, stack, table, tag, toggle, tools } from './widgets'
import { detail, studio, task } from './workbench'

let stamp = '',
  form: Json = {},
  manual: Json = {},
  preview: Json | null = null
let confirmed = '',
  mode: 'solve' | 'check' = 'solve'

function current() {
  const hw = model().hardware
  const driver = profile().clock_key ?? profile().driver
  const plugin = s.catalog.platforms?.find((p: Json) => p.family?.[driver])
  const family = plugin?.family[driver]
  const adapter = {
    ...s.catalog.adapters?.[profile().driver],
    clock: s.catalog.adapters?.[driver]?.clock,
  }
  const identity = JSON.stringify([s.path, hw.mcu, hw.cpu_hz, hw.clock])
  if (stamp !== identity) {
    stamp = identity
    mode = 'solve'
    const x = hw.clock ?? {}
    form = {
      cpu_hz: hw.cpu_hz,
      source: x.source || 'HSI',
      hse_hz: x.hse_hz ?? null,
      bypass: !!x.bypass,
      options: structuredClone(x.options || {}),
      ahb_hz: null,
      apb1_hz: null,
      apb2_hz: null,
      peripheral_hz: {},
    }
    manual = structuredClone(x)
    preview = null
    confirmed = ''
  }
  return { hw, adapter, family, plugin }
}
export function resetClock() {
  stamp = ''
}
function hz(v: unknown) {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—'
  return v >= 1000000
    ? String(v / 1000000) + ' MHz'
    : v >= 1000
      ? String(v / 1000) + ' kHz'
      : String(v) + ' Hz'
}
const local = { local: true, render: true }
function numberField(name: string, obj: Json, key: string, unit = 'Hz', placeholder = '') {
  return field(name, obj, key, { ...local, type: 'nullable', unit, placeholder: placeholder || tr('自动') })
}
function withoutEmpty(obj: Json): Json {
  const result: Json = {}
  for (const [k, v] of Object.entries(obj)) {
    if (v === undefined || v === null || v === '') continue
    if (typeof v === 'object' && !Array.isArray(v)) {
      const child = withoutEmpty(v)
      if (Object.keys(child).length) result[k] = child
    } else result[k] = v
  }
  return result
}
function body() {
  const values = withoutEmpty(mode === 'solve' ? form : manual)
  if (!values.source?.endsWith('HSE')) {
    delete values.hse_hz
    values.bypass = false
  }
  if (values.options) {
    const opts = values.options
    if (values.source !== 'HSI') delete opts.hsi_div
    if (!opts.lse_hz) delete opts.lse_bypass
    if (!opts.aux_hse_hz) delete opts.aux_bypass
    if (values.source?.endsWith('HSE')) {
      delete opts.aux_hse_hz
      delete opts.aux_bypass
    }
  }
  return values
}
function solve() {
  return task(mode === 'solve' ? tr('求解时钟') : tr('检查分频'), async () => {
    const { hw } = current()
    const clock = body()
    preview = null
    const result = await studio(mode, { mcu: hw.mcu, clock })
    if (result?.rates) {
      preview = result
      confirmed = JSON.stringify(clock)
    }
  })
}
function useClock() {
  const { hw, plugin } = current()
  if (!preview || preview.mcu !== hw.mcu || confirmed !== JSON.stringify(body()))
    throw new Error(tr('请重新核对频率。'))
  const solved = preview
  update(() => {
    hw.cpu_hz = solved.cpu_hz
    hw.clock = structuredClone(solved.clock)
    hw.platform = plugin.id
    stamp = ''
  })
  info(tr('已应用到草稿，保存前将核对设备和引脚。'))
}
function group(id: string, title: string, content: string, show = false) {
  return `<details data-id="clock-${id}" class="desk-detail" ${show ? 'open' : ''}><summary>${esc(title)}</summary>${content}</details>`
}
function chipBox(title: string, rate: unknown, hint = '', main = false) {
  return `<div class="clock-node ${main ? 'main' : ''}"><span>${esc(title)}</span><strong>${esc(hz(rate))}</strong>${hint ? '<small>' + esc(hint) + '</small>' : ''}</div>`
}
function tree(r: Json, x: Json) {
  const pll = x.pll
  const domain = r.domains || {}
  const rows = Object.entries(r.selected || {}).map(([name, src]) => [
    esc(name),
    esc(src),
    esc(hz(domain[String(src)])),
  ])
  const apb = current().family?.clock_controls?.one_apb
    ? ['PCLK1']
    : ['PCLK1', 'PCLK2', 'PCLK3', 'PCLK4'].filter((name, i) => i < 2 || domain[name])
  return stack(
    `<div class="clock-diagram">
    <div class="clock-column">${chipBox((r.source || 'HSI').replace(/^PLL_/, ''), r.input_hz, x.bypass ? 'Bypass' : x.options?.hsi_div ? 'HSI ÷ ' + x.options.hsi_div : '')}</div>
    ${pll ? `<div class="clock-column">${chipBox('PLL · VCO', r.pll_vco_hz, '÷ ' + pll.m + ' × ' + pll.n)}</div>` : ''}
    <div class="clock-column">${chipBox('SYSCLK', r.sys_hz, pll ? '÷ ' + pll.div : x.options?.sys_div ? '÷ ' + x.options.sys_div : '', true)}</div>
    <div class="clock-column">${chipBox('HCLK', r.ahb_hz, 'AHB ÷ ' + (x.ahb_div || 1))}</div>
    <div class="clock-column clock-branch">${apb.map((k, i) => chipBox(k, domain[k] ?? r['apb' + (i + 1) + '_hz'], i < 2 ? 'APB ÷ ' + (x['apb' + (i + 1) + '_div'] || 1) : '')).join('')}</div></div>`,
    row(
      tag('CPU · ' + hz(r.cpu_hz), 'green'),
      tag('TIM APB2 · ' + hz(r.tim_apb2_hz)),
      tag('TIM APB1 · ' + hz(r.tim_apb1_hz)),
      r.budget_hz ? tag(tr('预算时钟') + ' · ' + hz(r.budget_hz)) : '',
    ),
    row(
      r.flash_wait_states != null ? tag('Flash · ' + r.flash_wait_states + ' WS') : '',
      x.voltage_scale != null ? tag('VOS ' + x.voltage_scale) : '',
      r.operating_point ? tag(r.operating_point) : '',
      x.options?.tolerance_ppm != null ? tag('± ' + x.options.tolerance_ppm + ' ppm') : '',
    ),
    rows.length ? table([tr('外设'), tr('来源'), tr('输入频率')], rows) : '',
    Object.keys(domain).length
      ? group(
          'domains',
          tr('全部时钟域'),
          '<div class="clock-hz-list">' +
            Object.entries(domain)
              .map(([key, value]) => `<div><span>${esc(key)}</span><b>${esc(hz(value))}</b></div>`)
              .join('') +
            '</div>',
        )
      : '',
    Object.keys(r.storage_hz || {}).length
      ? table(
          [tr('存储输出'), tr('标称频率，向上取整至 Hz')],
          Object.entries(r.storage_hz).map(([name, value]) => [esc(name), esc(hz(value))]),
        )
      : '',
    Object.keys(r.adc || {}).length ? detail('adc-rates', 'ADC', r.adc) : '',
    Object.keys(r.peripheral_hz || {}).length
      ? detail('device-hz', tr('外设频率') + ' · Hz', r.peripheral_hz)
      : '',
  )
}
function settings(adapter: Json, controls: Json, options: Json, external: boolean) {
  const spec = adapter.clock
  const oscillator = Object.keys(spec.oscillators).filter((k) =>
    ['LSI', 'HSI48', 'HSIUSB48', 'CSI'].includes(k),
  )
  const enabled: string[] = (options.enable ??= [])
  const routes: Json = { ...adapter.selectors }
  const devices = s.catalog.devices[model().hardware.mcu] || {}
  for (const [name, sources] of Object.entries(controls.peripheral)) {
    if (Object.hasOwn(devices, name)) routes[name] = { sources }
  }
  const kernels: Json = (options.kernels ??= {})
  const keys = Object.keys(routes)
  const controlsFor = (name: string) => {
    const part = routes[name]
    const hint = part.instances?.length ? ' · ' + part.instances.join(', ') : ''
    return grid(
      field(name + hint, kernels, name, {
        ...local,
        choices: ['', ...part.sources.filter(Boolean)],
        placeholder: tr('自动'),
      }),
      mode === 'solve' ? numberField(tr('目标频率') + ' · ' + name, form.peripheral_hz, name) : '',
    )
  }
  const params = Object.keys(controls.auxiliary)
  const extra = Object.keys(form.peripheral_hz).filter((n) => !keys.includes(n))
  const fixed = Object.keys(devices).filter(
    (k) =>
      /^(USART|UART|LPUART|SPI|TIM|ADC|I2C|FDCAN|CAN)\d+$/.test(k) &&
      !keys.includes(k) &&
      !keys.some((n) => routes[n].instances?.includes(k)),
  )
  return stack(
    group(
      'osc',
      tr('辅助时钟和低速源'),
      stack(
        grid(
          ...oscillator.map((k) =>
            toggle(k, { on: enabled.includes(k) }, 'on', hz(spec.oscillators[k]), {
              ...local,
              onChange: (v) => {
                options.enable = v ? [...enabled, k] : enabled.filter((n) => n !== k)
              },
            }),
          ),
          numberField('LSE', options, 'lse_hz', 'Hz', '32768'),
          toggle(tr('LSE 旁路'), options, 'lse_bypass', '', local),
          external ? '' : numberField(tr('辅助 HSE'), options, 'aux_hse_hz'),
          external ? '' : toggle(tr('辅助 HSE 旁路'), options, 'aux_bypass', '', local),
        ),
        note(tr('LSI 和 LSE 用于低速外设。设置 RTC 前请核对备份域与现有时钟源。')),
      ),
    ),
    group(
      'mux',
      tr('外设时钟与目标频率'),
      stack(
        note(tr('留空时由求解器选择。共享同一字段的设备共用一个时钟源，指定的目标必须精确满足。')),
        ...keys.map(controlsFor),
        mode === 'solve' && fixed.length
          ? grid(...fixed.map((k) => numberField(k, form.peripheral_hz, k)))
          : '',
        mode === 'solve' && extra.length
          ? grid(...extra.filter((k) => !fixed.includes(k)).map((k) => numberField(k, form.peripheral_hz, k)))
          : '',
        numberField(tr('ADC 分频'), options, 'adc_div', ''),
      ),
    ),
    controls.outputs.length || params.length
      ? group(
          'outputs',
          tr('其他 PLL 输出与分频'),
          stack(
            grid(
              ...controls.outputs.map((name: string) =>
                numberField(name, (options.outputs ??= {}), name, ''),
              ),
            ),
            ...params.map((k) => {
              const fields = (options[k] ??= {})
              return group(
                'aux-' + k,
                k.toUpperCase(),
                grid(
                  ...['m', 'n', ...controls.auxiliary[k]].map((v) =>
                    numberField(v.toUpperCase(), fields, v, ''),
                  ),
                ),
              )
            }),
            note(tr('填写辅助 PLL 时需同时指定 M、N 和至少一路输出分频。')),
          ),
        )
      : '',
  )
}

export function clockTree() {
  const { hw, adapter, family, plugin } = current()
  if (!adapter?.clock || !family?.clock_controls) return note(tr('此平台未安装可编辑的静态时钟树。'))
  const spec = adapter.clock,
    controls = family.clock_controls
  const x = mode === 'solve' ? form : manual
  const external = x.source?.endsWith('HSE')
  const options = (x.options ??= {})
  const edit = mode === 'check'
  const valid = !!preview && confirmed === JSON.stringify(body())
  const old = s.preview?.model?.hardware
  const previous =
    old?.mcu === hw.mcu && JSON.stringify(old?.clock) === JSON.stringify(hw.clock) ? s.preview?.rates : null
  const rates = valid ? preview?.rates : previous
  const treeClock = valid ? preview?.clock : hw.clock
  const limit = x.bypass ? spec.bypass : spec.crystal
  const change = () => {
    if (!edit) manual = structuredClone(valid ? preview!.clock : hw.clock || family.preset?.clock || {})
    mode = edit ? 'solve' : 'check'
    preview = null
    s.render()
  }
  const apply = btn(tr('应用到草稿'), useClock, {
    kind: 'primary',
    icon: 'check',
    id: 'apply-clock',
    disabled: !valid,
  })
  return stack(
    panel(
      tr('时钟路径'),
      stack(
        rates ? tree(rates, treeClock || {}) : note(tr('完成求解或修正配置后显示各节点频率。')),
        preview && !valid ? note(tr('输入已修改，请重新核对频率。'), 'warn') : '',
        valid ? detail('clock-preview', tr('预览配置') + ' · hardware.toml', preview?.toml) : '',
        row(tag(hw.mcu), tag(plugin.id), tag(valid ? tr('待应用方案') : tr('当前工程')), tag(tr('理论频率'))),
      ),
      tools(valid ? apply : ''),
    ),
    panel(
      edit ? tr('手动分频') : tr('时钟目标'),
      stack(
        grid(
          edit ? tag(x.source) : field(tr('系统时钟源'), x, 'source', { ...local, choices: family.clocks }),
          edit ? '' : numberField('CPU', x, 'cpu_hz'),
          external ? numberField('HSE', x, 'hse_hz', 'Hz', '8000000') : '',
          external ? toggle(tr('有源时钟旁路'), x, 'bypass', hz(limit[0]) + ' – ' + hz(limit[1]), local) : '',
          controls.vdd_floor ? numberField(tr('最低电压'), options, 'vdd_min_mv', 'mV') : '',
          controls.ldo ? toggle(tr('已确认 H7 的 LDO 接线'), options, 'confirm_ldo', '', local) : '',
          numberField(tr('总时钟容差'), options, 'tolerance_ppm', 'ppm'),
          ...(controls.prescalers || [])
            .filter((k: string) => k !== 'hsi_div' || x.source === 'HSI')
            .map((k: string) => numberField(k, options, k, '')),
        ),
        edit
          ? grid(
              ...(x.pll ? ['m', 'n', 'div'].map((k) => numberField('PLL · ' + k, x.pll, k, '')) : []),
              ...['ahb_div', 'apb1_div', 'apb2_div', 'voltage_scale', 'flash_wait_states'].map((k) =>
                numberField(k, x, k, ''),
              ),
            )
          : group(
              'bus',
              tr('总线目标频率'),
              grid(
                ...(controls.one_apb ? ['ahb_hz', 'apb1_hz'] : ['ahb_hz', 'apb1_hz', 'apb2_hz']).map((k) =>
                  numberField(k.split('_')[0].toUpperCase(), x, k),
                ),
              ),
            ),
        controls.one_apb ? note(tr('两组 APB 参数对应同一个分频器，手动调整时请保持一致。')) : '',
        settings(adapter, controls, options, external),
        note(tr('供电、振荡器和容差由板级设计提供，频率不代表实测值。')),
        tools(
          btn(edit ? tr('检查分频') : tr('求解时钟'), solve, {
            kind: 'primary',
            icon: 'check',
            id: 'solve-clock',
          }),
          btn(edit ? tr('返回求解') : tr('手动分频'), change, {
            id: 'manual-clock',
            disabled: !edit && !valid && !hw.clock,
          }),
          btn(
            tr('还原输入'),
            () => {
              stamp = ''
              s.render()
            },
            { kind: 'quiet', id: 'reset-clock-form' },
          ),
        ),
        valid
          ? stack(
              row(
                stateTagClock(preview!.rates),
                btn(tr('应用到草稿'), useClock, { id: 'commit-clock', kind: 'soft' }),
              ),
            )
          : '',
      ),
      tag(family.series),
    ),
    group(
      'limits',
      tr('工作区间和上限'),
      table(
        ['ID', 'VOS', 'SYSCLK', 'HCLK', 'APB1', 'APB2', 'WS'],
        spec.operating.map((p: Json) => [
          esc(p.id),
          esc(p.scale),
          hz(p.sys),
          hz(p.ahb),
          hz(p.apb[0]),
          hz(p.apb[1]),
          esc(p.max_ws),
        ]),
      ),
    ),
  )
}
function stateTagClock(r: Json) {
  return tag(
    'CPU · ' +
      hz(r.cpu_hz) +
      '   HCLK · ' +
      hz(r.ahb_hz) +
      '   PCLK1 · ' +
      hz(r.apb1_hz) +
      '   PCLK2 · ' +
      hz(r.apb2_hz),
    'green',
  )
}
