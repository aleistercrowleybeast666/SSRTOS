import type { Device, Json } from './api'
import { tr } from './locale'
import { update } from './state'
import { btn, field, grid, note, stack } from './widgets'

type Input = { ch: number; label: string }
function inputs(d: Device, route: Json) {
  const list: Input[] = []
  for (const pad of d.pins) {
    const ch = route.pins[pad]?.match(/_INP?(\d+)$/)?.[1]
    if (ch != null) list.push({ ch: Number(ch), label: pad })
  }
  for (const [name, key] of [
    ['temperature', 'temperature'],
    ['vbat', 'vbat'],
    ['vrefint', 'vref'],
  ]) {
    const ch = route.adc?.[key]
    if (d.settings[name] === 1 && ch != null)
      list.push({ ch, label: name === 'temperature' ? tr('片内温度') : name.toUpperCase() })
  }
  return list
}
const key = (item: Input) => 'rank_ch' + item.ch
const fields = (d: Device) => Object.keys(d.settings).filter((k) => /^rank_ch\d+$/.test(k))
function ordered(d: Device, list: Input[]) {
  return list.slice().sort((a, b) => (d.settings[key(a)] ?? Infinity) - (d.settings[key(b)] ?? Infinity))
}
function write(d: Device, list: Input[]) {
  for (const k of fields(d)) delete d.settings[k]
  list.forEach((item, i) => (d.settings[key(item)] = i + 1))
}

// On edits, retain the relative order of existing inputs and append new ones.
// Rendering a hand-edited or migrated configuration never writes back.
export function refreshRanks(d: Device, route?: Json) {
  if (!route?.adc || d.settings.scan !== 1 || !fields(d).length) return
  const list = inputs(d, route)
  if (new Set(list.map(key)).size === list.length) write(d, ordered(d, list))
}

export function scanOrder(d: Device, route: Json, special: Set<string>) {
  const list = inputs(d, route)
  const active = fields(d)
  const seq = ordered(d, list)
  if (new Set(seq.map(key)).size !== seq.length)
    return note(tr('多个信号共用同一 ADC 输入。请保留一个。'), 'warn')
  const invalid =
    active.length && (active.length !== seq.length || seq.some((x, i) => d.settings[key(x)] !== i + 1))
  const reset = active.length
    ? btn(tr('按引脚和内部输入恢复默认顺序'), () => update(() => write(d, [])), { kind: 'small' })
    : ''
  if (invalid) return stack(note(tr('顺序表与输入不符。请修正序号或恢复默认顺序。'), 'warn'), reset)
  active.forEach((k) => special.add(k))
  if (!seq.length) return note(tr('请先选择模拟引脚或内部输入。'))
  const title = (x: Input) => x.label + ' · CH' + x.ch
  return stack(
    note(tr('采样顺序') + '  ' + seq.map(title).join(' → ')),
    seq.length > 1
      ? grid(
          ...seq.map((x, i) => {
            const k = key(x)
            return field(title(x), { [k]: i + 1 }, k, {
              title: tr('采样序号') + ' · ' + k,
              choices: seq.map((_, j) => String(j + 1)),
              render: true,
              onChange(n: number) {
                if (!Number.isInteger(n) || n < 1 || n > seq.length) return
                seq.splice(i, 1)
                seq.splice(n - 1, 0, x)
                write(d, seq)
              },
            })
          }),
        )
      : '',
    reset,
  )
}
