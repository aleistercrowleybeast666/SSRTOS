import { Device, Json } from './api'
import { tr } from './locale'
import { model, update, info, hex, profile } from './state'
import { btn, esc, field, grid, note, stack } from './widgets'

export function partitionSummary(plan: Json) {
  return (
    hex(plan.start) +
    ' · ' +
    plan.bytes +
    ' B · ' +
    tr('擦除单元') +
    ' ' +
    plan.erase_bytes +
    ' B · ' +
    tr('编程单位') +
    ' ' +
    plan.program_bytes +
    ' B'
  )
}

// No automatic choice of a data area, bank mode or write owner. This form
// only edits the project. All geometry checks still run in ss-config.
export function dataPartition(device: Device) {
  const { hardware: hw, system: sys } = model()
  const options = device.settings
  const bound = (id: string) => (hw.bindings?.[id] ?? id) === 'FLASH'
  const grants = sys.apps.flatMap((app) =>
    app.permissions.filter((p) => bound(p.device)).map((p) => ({ app, p })),
  )
  const writes = grants.filter(({ p }) => p.rights.includes('write'))
  const keys = ['write_start', 'write_bytes', 'maintenance', 'vdd_min_mv']
  const configured = keys.some((k) => k in options)
  if (sys.mode !== 'Standard' || sys.kernel.mpu)
    return note(tr('片内 Flash 数据区仅支持平坦内存的 Standard 工程。'))
  const form: Json = {
    dataOwner: writes[0]?.app.name ?? '',
    dataStart: options.write_start ?? null,
    dataBytes: options.write_bytes ?? null,
    dataVdd: options.vdd_min_mv ?? null,
    dataMode: options.maintenance ?? null,
  }
  const replaceable =
    writes.every(
      ({ p }) =>
        p.exclusive &&
        p.first === options.write_start &&
        p.last === options.write_start + options.write_bytes - 1 &&
        p.rights.length === 2 &&
        p.rights.includes('read'),
    ) && writes.length <= 1
  const drop = () => {
    for (const { app, p } of writes) app.permissions.splice(app.permissions.indexOf(p), 1)
    for (const k of keys) delete options[k]
  }
  const set = () => {
    const app = sys.apps.find((a) => a.name === form.dataOwner)
    const first = form.dataStart,
      count = form.dataBytes
    if (!app || ![first, count, form.dataVdd, form.dataMode].every(Number.isSafeInteger) || count <= 0) {
      info(tr('请填写所有分区参数，并选择独占应用。'))
      return
    }
    if (first < profile().flash + hw.flash_bytes || first + count > profile().flash + profile().flash_bytes) {
      info(tr('数据区必须避开固件预留空间，并位于标称容量内。'))
      return
    }
    if (!sys.kernel.enforce_permissions) {
      info(tr('请先在内核页启用设备权限检查。'))
      return
    }
    if (!replaceable || grants.some((g) => !writes.includes(g) && (!g.p.exclusive || g.app !== app))) {
      info(tr('现有 Flash 权限冲突，请在授权页手动核对。'))
      return
    }
    update(() => {
      drop()
      Object.assign(options, {
        init: 1,
        write_start: first,
        write_bytes: count,
        vdd_min_mv: form.dataVdd,
        maintenance: form.dataMode,
      })
      app.permissions.push({
        device: 'FLASH',
        first,
        last: first + count - 1,
        exclusive: true,
        rights: ['read', 'write'],
      })
    })
  }
  const notice = '<div class="note" id="data-partition" hidden></div>'
  return stack(
    notice,
    '<details data-id="internal-data"><summary>' +
      esc(tr('片内 Flash 数据区')) +
      '</summary>' +
      stack(
        note(
          tr(
            '默认只读。请先在硬件页限定固件上限。此设置只会编辑草稿，不擦写芯片。同 Bank 操作可能暂停取指。',
          ),
          'warn',
        ),
        note(
          esc(
            tr('固件预留结束地址（不含）') +
              ' ' +
              hex(profile().flash + hw.flash_bytes) +
              ' · ' +
              tr('芯片末地址（不含）') +
              ' ' +
              hex(profile().flash + profile().flash_bytes),
          ),
        ),
        grid(
          field(tr('独占应用'), form, 'dataOwner', {
            choices: ['', ...sys.apps.map((a) => a.name)],
            local: true,
          }),
          field(tr('数据区绝对地址'), form, 'dataStart', { local: true, type: 'hex' }),
          field(tr('数据区字节数'), form, 'dataBytes', { local: true, type: 'nullable' }),
          field(tr('保证供电下限 (mV)'), form, 'dataVdd', {
            local: true,
            type: 'nullable',
            min: 2700,
            max: 3600,
          }),
          field(tr('擦写方式'), form, 'dataMode', {
            local: true,
            type: 'nullable',
            choices: ['', '0', '1'],
            choiceLabels: { 0: tr('独立 Bank 2'), 1: tr('同 Bank 单线程维护') },
          }),
        ),
        btn(tr('填入分区和独占读写授权'), set, { kind: 'soft' }),
        configured && replaceable ? btn(tr('撤销分区和写入授权'), () => update(drop), { kind: 'quiet' }) : '',
      ) +
      '</details>',
  )
}
