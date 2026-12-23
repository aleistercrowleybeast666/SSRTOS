import { Hardware } from './api'
import { tr } from './locale'
import { model, state as s, update, info } from './state'
import { btn, field, grid, note, stack, toggle } from './widgets'

export function fmcOwner(hw: Hardware) {
  const sys = model().system
  const existing = hw.devices.find((d) => d.name === 'FMC')
  const bound = (name: string) => (hw.bindings?.[name] ?? name) === 'FMC'
  const owners = sys.apps.filter((a) => a.permissions.some((p) => bound(p.device)))
  if (existing?.settings.init === 1 || owners.length) {
    return stack(
      note(tr('在外设页核对 FMC 接线，在权限页调整范围。映射不会增加链接 RAM。')),
      btn(tr('查看 FMC 引脚'), () => s.navigate('pcb'), { kind: 'soft' }),
      btn(tr('编辑分区与授权'), () => s.navigate('permissions'), { kind: 'soft' }),
    )
  }
  if (sys.mode !== 'Standard' || sys.kernel.mpu)
    return note(tr('此配置可试算时序。直接映射仅用于未启用 MPU 的 Standard 工程。'))
  const db = s.catalog.devices[hw.mcu]?.FMC
  if (!db) return note(tr('当前封装没有完整的 SDRAM 引脚组。'))
  const available = Object.keys(db.pins).filter((pin) => db.pins[pin] === 'FMC_SDNWE')
  const select = {
    fmcOwner: sys.apps[0]?.name ?? '',
    fmcNwe: existing?.pins.find((p) => available.includes(p)) ?? available[0],
    fmcOffset: 0,
    fmcBytes: 4096,
    fmcWrite: false,
  }
  function attach() {
    const app = sys.apps.find((a) => a.name === select.fmcOwner)
    const p = s.preview?.sdram
    if (s.checking || s.error || !p || !app) {
      info(tr('请先完成时序试算并选择所有者。'))
      return
    }
    if (!p.pin_choices) {
      info(tr('当前封装或位宽没有完整的 SDRAM 引脚组。'))
      return
    }
    const assignments: Record<string, string> = {}
    for (const [sig, choices] of Object.entries(p.pin_choices as Record<string, string[]>)) {
      const pad = sig === 'FMC_SDNWE' ? select.fmcNwe : choices[0]
      if (
        !choices.includes(pad) ||
        db.pins[pad] !== sig ||
        assignments[pad] ||
        hw.devices.some((d) => d !== existing && d.pins.includes(pad)) ||
        (hw.pins[pad] && hw.pins[pad] !== sig)
      ) {
        info(tr('请先处理引脚冲突') + ' · ' + pad + ' / ' + sig)
        return
      }
      assignments[pad] = sig
    }
    if (existing?.pins.some((p) => !assignments[p])) {
      info(tr('现有 FMC 接线与试算不一致，请先复核外设页。'))
      return
    }
    const first = select.fmcOffset,
      count = select.fmcBytes
    if (
      !Number.isSafeInteger(first) ||
      !Number.isSafeInteger(count) ||
      first < 0 ||
      count <= 0 ||
      first % 4 !== 0 ||
      count % 4 !== 0 ||
      first + count > p.bytes
    ) {
      info(tr('范围须为容量内的整字，长度不能为零。'))
      return
    }
    if (!sys.kernel.enforce_permissions) {
      info(tr('请先在内核页启用设备权限检查。'))
      return
    }
    update(() => {
      const dev = existing ?? { name: 'FMC', settings: { init: 0 }, dma: null, irq: null, pins: [] }
      if (!existing) hw.devices.push(dev)
      dev.pins = Object.keys(assignments)
      dev.settings.init = 1
      Object.assign(hw.pins, assignments)
      app.permissions.push({
        device: 'FMC',
        first,
        last: first + count - 1,
        exclusive: true,
        rights: select.fmcWrite ? ['read', 'write'] : ['read'],
      })
    })
  }
  return stack(
    note(tr('按当前试算填写引脚和独占权限。仅修改工程草稿，保存前请核对 SDRAM 型号和接线。')),
    grid(
      field(tr('独占应用'), select, 'fmcOwner', { local: true, choices: sys.apps.map((a) => a.name) }),
      field('FMC_SDNWE', select, 'fmcNwe', { local: true, choices: available }),
      field(tr('起始字节'), select, 'fmcOffset', { local: true, min: 0 }),
      field(tr('授权字节数'), select, 'fmcBytes', { local: true, min: 4 }),
    ),
    toggle(tr('允许写入 SDRAM'), select, 'fmcWrite', '', { local: true }),
    btn(tr('填入 FMC 接线与权限'), attach, { kind: 'soft' }),
  )
}
