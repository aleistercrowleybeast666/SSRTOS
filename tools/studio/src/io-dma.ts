import type { Device, Json } from './api'
import { tr } from './locale'
import { state as s, profile, model } from './state'
import { esc, field, grid, note, stack, toggle, row, tag } from './widgets'

export function hasDma(d: Device) {
  return Object.keys(d.settings).some((k) => k.startsWith('dma_'))
}

function label(driver: string, slot: number, selector: number) {
  const unit = slot <= 8 ? 1 : 2
  const n = (slot - 1) % 8
  if (driver === 'h743' && slot > 16)
    return '#' + slot + ' · BDMA Ch' + n + ' / DMAMUX2 REQ' + selector + ' · SRAM4'
  const route = driver !== 'f407' && driver !== 'h743' ? 'Ch' + (n + 1) : 'S' + n
  const suffix = driver === 'f103' ? '' : (driver === 'f407' ? ' / Ch' : ' / REQ') + selector
  return '#' + slot + ' · DMA' + unit + ' ' + route + suffix
}

function slot(d: Device, dir: string, candidates: number[][], driver: string) {
  const key = 'dma_' + dir + '_slot'
  const labels: Record<string, string> = { '': tr('自动分配') }
  for (const [n, sel] of candidates) {
    const claims = model().hardware.devices.flatMap((other) => {
      const held = ['rx', 'tx'].filter(
        (side) => other.settings['dma_' + side + '_slot'] === n && !(other === d && dir === side),
      )
      if (other.dma && n === (driver === 'f407' ? 7 : 1)) held.push('legacy')
      return held.map((side) => other.name + ' ' + side.toUpperCase())
    })
    labels[n] = label(driver, n, sel) + (claims.length ? ' · ' + tr('已指定') + ' ' + claims.join(', ') : '')
  }
  return field('DMA ' + dir.toUpperCase(), { [key]: d.settings[key] ?? null }, key, {
    choices: Object.keys(labels).sort((a, b) => Number(a) - Number(b)),
    choiceLabels: labels,
    type: 'nullable',
    render: true,
    onChange: (n: number | null) => {
      if (n == null) delete d.settings[key]
      else d.settings[key] = n
    },
  })
}

// The two directions of a burst must be owned by the same application. Do not
// change application rights, pins or UART direction in response to a click.
export function dmaControls(d: Device, special: Set<string>) {
  const driver = profile().driver,
    pins = s.catalog.adapters[profile().dma_key ?? profile().clock_key ?? driver]?.dma
  if (!pins) return ''
  const adc = d.name.startsWith('ADC'),
    spi = d.name.startsWith('SPI'),
    uart = /^(US?ART|LPUART)\d+$/.test(d.name)
  const i2c = d.name.startsWith('I2C')
  if (!(adc || spi || uart || i2c)) return ''
  const specs: Record<string, number[][]> = {
    tx: adc ? [] : (pins[d.name + '_TX'] ?? []),
    rx: pins[adc ? d.name : d.name + '_RX'] ?? [],
  }
  if ((!specs.tx.length && !specs.rx.length) || (spi && (!specs.tx.length || !specs.rx.length))) return ''
  const opts = d.settings
  const single = spi && opts.half_duplex === 1
  const pair = spi && !single
  const reasons = [
    !opts.init ? tr('启用初始化') : '',
    d.dma ? tr('清除旧版 DMA 路由') : '',
    adc && !opts.scan ? tr('启用扫描') : '',
    (!uart && opts.rx_irq) || opts.event_irq ? tr('关闭接收或事件中断') : '',
  ].filter(Boolean)
  const fields: string[] = [],
    switches: string[] = []
  const active = hasDma(d)
  for (const dir of ['tx', 'rx']) {
    if (!specs[dir].length) continue
    const key = 'dma_' + dir
    const on = opts[key] === 1
    if (opts[key] !== undefined && opts[key] !== 1) continue // preserve malformed drafts for repair
    special.add(key)
    if (on) {
      special.add(key + '_slot')
      fields.push(slot(d, dir, specs[dir], driver))
    }
    if (pair && dir === 'rx') continue
    switches.push(
      toggle(pair ? 'DMA TX + RX' : 'DMA ' + dir.toUpperCase(), { [key]: on }, key, '', {
        disabled:
          !on &&
          (reasons.length > 0 ||
            (single && dir === 'rx' && driver !== 'h743') ||
            (uart && (dir === 'rx' ? !!opts.rx_irq || opts.direction === 1 : opts.direction === 2))),
        render: true,
        onChange(v: boolean) {
          for (const k of pair ? ['dma_tx', 'dma_rx'] : [key]) {
            if (v) opts[k] = 1
            else {
              delete opts[k]
              delete opts[k + '_slot']
              if (k === 'dma_rx') delete opts.dma_circular
            }
          }
        },
      }),
    )
  }
  if (uart && opts.dma_rx === 1 && (opts.dma_circular === 1 || opts.dma_circular === undefined)) {
    special.add('dma_circular')
    const enabled = opts.dma_circular === 1
    switches.push(
      toggle(
        tr('环形接收'),
        { dma_circular: enabled },
        'dma_circular',
        tr('每半区 32 字节。可选 IDLE 读取短报文，需留出重装时间。'),
        {
          render: true,
          onChange(v: boolean) {
            if (v) opts.dma_circular = 1
            else delete opts.dma_circular
          },
        },
      ),
    )
  }
  if (!switches.length) return ''
  const details = stack(
    row(...switches),
    fields.length ? grid(...fields) : '',
    reasons.length ? note(reasons.join(' · '), 'warn') : '',
    active
      ? note(
          tr('开启周期节拍和权限检查。由同一应用独占设备，授权 DMA，并为 TX 授予写、RX 授予读。') +
            (uart ? ' ' + tr('收发可分别选 DMA。另一方向可轮询，未选 DMA RX 时也可用接收中断。') : ''),
        )
      : '',
  )
  return (
    '<details data-id="dma-' +
    esc(d.name) +
    '" ' +
    (active ? 'open' : '') +
    '><summary>' +
    esc(tr('DMA 请求与通道')) +
    '</summary>' +
    details +
    '</details>'
  )
}

// Only display the CLI allocation for the exact validated model. A just-edited
// field must invalidate the old result before the asynchronous draft finishes.
export function resolvedDma() {
  if (s.checking || s.error || s.sourceDirty || !s.preview?.dma?.length) return ''
  return stack(
    ...s.preview.dma.map((r: Json) =>
      row(
        tag(r.device),
        tag(r.owner),
        ...['tx', 'rx']
          .filter((k) => r[k])
          .map((k) =>
            tag(k.toUpperCase() + ' ' + label(profile().driver, r[k].slot, r[k].selector), 'green'),
          ),
      ),
    ),
  )
}
