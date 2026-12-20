import type { Port } from './api'
import { tr } from './locale'
import { enumValues, profile, state } from './state'
import { checks, field, grid } from './widgets'

const scalar = ['u32', 'u8', 'bytes4']
const custom = '@record'

export function isRecord(p: Port): boolean {
  return !scalar.includes(p.data_type) || !!p.message_bytes || !!p.schema_version
}

function channels(type: string) {
  if (type === 'u8') return ['Stream']
  if (type === 'bytes4') return ['Buffer']
  if (type === 'u32') return ['State', 'Queue', 'Event', 'Rpc']
  return ['State', 'Queue', 'Buffer']
}

export function typePicker(p: Port) {
  const schema = state.catalog.schema?.system?.definitions?.Port?.properties
  const records = schema?.message_bytes && schema.schema_version && profile().cpu?.startsWith('cortex-m')
  // Keep an unsupported or invalid declaration editable until the user changes it.
  const choice = { data_type: isRecord(p) ? custom : p.data_type }
  return field(tr('数据类型'), choice, 'data_type', {
    choices: records ? [...scalar, custom] : scalar,
    choiceLabels: { [custom]: tr('定长消息') },
    render: true,
    onChange: (type: string) => {
      if (type === custom) {
        p.data_type = 'Sample'
        p.message_bytes = 64
        p.schema_version = 1
      } else {
        p.data_type = type
        delete p.message_bytes
        delete p.schema_version
      }
      const allowed = channels(type)
      const compatible = p.accepts.filter((channel) => allowed.includes(channel))
      p.accepts = compatible.length ? compatible : [allowed[0]]
    },
  })
}

export function typeFields(p: Port) {
  const fields = isRecord(p)
    ? grid(
        field(tr('消息类型名'), { recordName: p.data_type }, 'recordName', {
          onChange: (name: string) => {
            p.data_type = name
          },
        }),
        field(tr('消息长度'), p, 'message_bytes', { type: 'number', min: 1, max: 512, unit: 'B' }),
        field(tr('格式版本'), p, 'schema_version', { type: 'number', min: 1, max: 65535 }),
      )
    : ''
  const allowed = channels(isRecord(p) ? custom : p.data_type)
  const options = enumValues('Channel').filter((c) => allowed.includes(c) || p.accepts.includes(c))
  return fields + checks(p.accepts, options)
}

export function formatType(p: Port) {
  return isRecord(p)
    ? `${p.data_type} · ${p.message_bytes ?? '?'} B · v${p.schema_version ?? '?'}`
    : p.data_type
}

export function sameType(a: Port, b: Port) {
  return (
    a.data_type === b.data_type &&
    (a.message_bytes ?? 0) === (b.message_bytes ?? 0) &&
    (a.schema_version ?? 0) === (b.schema_version ?? 0)
  )
}
