import { cli, type Json, type Snapshot } from './api'
import { tr } from './locale'
import { model, names, protectedMode, state as s } from './state'
import { audit, detail, studio, task } from './workbench'
import { btn, esc, field, input, note, panel, row, stack, table, tag, toggle, tools } from './widgets'

const direct = { instance: '', api: 'LL' }
const draft = { owner: '', scope: 'selected', transfer: false }
const pick: Record<string, string> = Object.create(null)
let stamp = -1
let report: Json | null = null
let result: Json | null = null

export function resetAssessment() {
  report = result = null
  stamp = -1
}
async function isCurrent() {
  if (s.dirty || s.sourceDirty || (await cli<Snapshot>('editor')).revision !== s.revision)
    throw new Error(tr('磁盘配置已变化。请重新载入后再操作。'))
}
async function read() {
  resetAssessment()
  const revision = s.version
  await isCurrent()
  const current = await studio('assess-project')
  await isCurrent()
  if (current?.diagnostic?.message && !current.mode)
    throw new Error(current.diagnostic.code + ' ' + current.diagnostic.message)
  if (
    !current ||
    revision !== s.version ||
    current.part !== model().hardware.mcu ||
    current.mode !== model().system.mode
  )
    throw new Error(tr('报告与当前工程或目标不匹配。请重新载入并检查。'))
  report = current
  stamp = revision
  draft.owner = current.backends?.selection?.owner ?? names()[0] ?? ''
  draft.transfer = false
  direct.instance = ''
  direct.api = 'LL'
  for (const name of Object.keys(pick)) delete pick[name]
  const db: Record<string, Json> = current.backends?.controllers ?? {}
  for (const [k, c] of Object.entries(db)) if (c.declared || c.pin_free_timer) pick[k] = c.backend ?? ''
  draft.scope = Object.values(db).some((c) => c.declared) ? 'selected' : 'optional'
}
export async function assessProject() {
  if (s.dirty || s.sourceDirty) return
  await task(tr('识别平台及驱动'), read)
}
function assignments() {
  return Object.keys(pick)
    .filter((k) => pick[k] === 'HAL' || pick[k] === 'LL')
    .sort()
    .map((k) => k + '=' + pick[k])
}
async function preview() {
  const selection = assignments()
  const action = selection.length ? 'vendor' : 'vendor-clear'
  const data: Json = selection.length
    ? { owner: draft.owner, transfer: draft.transfer, select: selection.join(',') }
    : {}
  await task(tr('复核驱动选择'), async () => {
    result = null
    await isCurrent()
    const proposed = await studio(action, data)
    if (!proposed) return
    await isCurrent()
    result = { ...proposed, action, data }
  })
}
async function commit() {
  const plan = result
  if (!plan || s.version !== stamp || s.dirty || s.sourceDirty) return
  if (
    !(await s.confirm(
      tr('应用驱动配置？'),
      [
        plan.data.select ?? tr('移除厂商绑定'),
        ...(plan.changes ?? []),
        tr('保留旧快照和用户代码。请重新构建并复核制品。'),
      ].join('\n'),
      tr('应用配置'),
    ))
  )
    return
  if (result !== plan || stamp !== s.version) return
  await task(tr('应用配置'), async () => {
    await isCurrent()
    result = null
    const answer = await studio(plan.action, { ...plan.data, review: plan.review }, { apply: true })
    if (!answer?.applied) throw new Error(tr('未应用驱动配置。请重新预览。'))
    await s.loadProject()
    if (!s.model) return
    s.page = 'migration'
    await read()
    s.notice = '已更新控制器所有权，请检查应用调用和权限。'
  })
}
function review() {
  if (!result) return ''
  return panel(
    tr('待应用的变更'),
    stack(
      row(
        tag(result.data.owner ?? tr('移除厂商绑定')),
        tag(result.data.select ?? (report?.tier === 'cubemx_standard' ? tr('未绑定') : 'Native')),
      ),
      ...(result.changes ?? []).map((t: string) => note(t, 'warn')),
      result.snapshot
        ? note(
            result.snapshot.prefix +
              ' · ' +
              result.snapshot.file_count +
              ' ' +
              tr('个文件') +
              ' · SHA-256 ' +
              result.snapshot.sha256,
          )
        : '',
      detail('vendor-hardware', 'hardware.toml', result.hardware_toml),
      detail('vendor-system', 'system.toml', result.system_toml),
      detail('vendor-snapshot', tr('来源及许可'), result.snapshot),
      row(
        btn(tr('应用配置'), commit, { id: 'backend-apply', kind: 'primary' }),
        btn(tr('取消'), () => {
          result = null
          s.render()
        }),
      ),
    ),
  )
}
// Generic Standard projects have no compiled Native inventory. Keep proposals
// separate from declared controllers until the local pack and the CLI agree.
function directView(db: Record<string, Json>) {
  const restricted = protectedMode() || !!model().system.kernel.mpu
  if (restricted)
    return note(tr('当前使用 Protected 或 MPU。厂商直调和轮询桥接尚未通过隔离验证，保持 Native。'), 'warn')
  const assigned = assignments()
  const local = {
    local: true,
    render: true,
    onChange() {
      result = null
    },
  }
  const remove = (key: string) => {
    delete pick[key]
    result = null
    s.render()
  }
  const insert = () => {
    const key = direct.instance.trim().toUpperCase()
    if (!/^[A-Z][A-Z0-9]{1,20}$/.test(key) || pick[key] || assigned.length >= 32)
      throw new Error(tr('请输入一个未添加的控制器名称。每个工程最多选择 32 个。'))
    pick[key] = direct.api
    direct.instance = ''
    result = null
    s.render()
  }
  const rows = Object.keys(pick)
    .sort()
    .map((key) => [
      '<strong class="mono">' + esc(key) + '</strong>',
      esc(db[key]?.backend ?? tr('未绑定')),
      input(pick, key, { ...local, choices: ['HAL', 'LL'], title: key + ' · ' + tr('后端') }),
      btn(tr('删除'), () => remove(key), { id: 'direct-remove-' + key, kind: 'quiet small' }),
    ])
  const incomplete = !!direct.instance.trim()
  const changes = assigned.length > 0 || !!report?.backends?.selection
  return panel(
    tr('按控制器选择后端'),
    stack(
      note(
        tr(
          '通用 Standard 由一个应用直接调用厂商驱动。填写控制器并添加，预览时用本地 CMSIS 设备头核对实例。引脚和初始化由应用负责。',
        ),
      ),
      row(
        field(tr('厂商后端所有者'), draft, 'owner', { ...local, choices: names() }),
        field(tr('物理控制器'), direct, 'instance', { ...local, placeholder: 'USART2' }),
        field(tr('后端'), direct, 'api', { ...local, choices: ['HAL', 'LL'] }),
        btn(tr('添加控制器'), insert, { id: 'direct-add', kind: 'soft', icon: 'new' }),
      ),
      table([tr('控制器'), tr('当前'), tr('拟选后端'), ''], rows, tr('尚未选择控制器。每次添加一个。')),
      row(
        btn(assigned.length ? tr('选择本地 Cube 包并预览') : tr('预览移除绑定'), preview, {
          id: 'backend-plan',
          kind: 'soft',
          disabled: !changes || incomplete,
        }),
      ),
      incomplete ? note(tr('请先添加控制器或清空输入框。')) : '',
      detail('backend-notes', tr('适配限制'), report?.backends?.limitations),
    ),
  )
}

function tableView(db: Record<string, Json>) {
  if (report?.tier === 'cubemx_standard') return directView(db)
  const devices = model().hardware.devices
  const k = model().system.kernel
  const restricted = protectedMode() || !!k.mpu
  const local = {
    local: true,
    render: true,
    onChange() {
      result = null
    },
  }
  const checks = report?.backends?.review?.owners?.[draft.owner] ?? {}
  const all = Object.entries(db)
  const controllerRows = all.filter(
    ([n, c]) =>
      draft.scope === 'all' ||
      c.declared ||
      pick[n] === 'LL' ||
      pick[n] === 'HAL' ||
      (c.pin_free_timer && draft.scope === 'optional'),
  )
  const rows = controllerRows.map(([n, c]) => {
    const d = devices.find((item) => item.name === n)
    const direct = d?.settings.init !== 1
    const check = checks[n]
    const explain = (api: string) => {
      const value = check?.[api]
      if (!value) return !c[api]?.extension ? '—' : c[api].bridge ? tr('轮询 / 扩展') : tr('仅扩展')
      if (value.status !== 'CANDIDATE')
        return '<span title="' + esc(value.reason) + '">' + tr('不可用') + '</span>'
      return value.path === 'standard_polling' ? tr('轮询') : tr('直接扩展')
    }
    const possible = ['HAL', 'LL'].filter((api) => check?.[api]?.status === 'CANDIDATE')
    const needsTransfer = possible.some((api) => check[api]?.transfer_grants > 0)
    const choice = c.native && (!c.pin_free_timer || d) ? 'Native' : ''
    const variant =
      c.path === 'standard_polling' ? tr('轮询') : c.path === 'direct_extension' ? tr('直接扩展') : ''
    const status =
      !c.declared && !c.pin_free_timer
        ? tr('先添加实例')
        : needsTransfer && !draft.transfer
          ? tr('需移交独占授权')
          : !possible.length
            ? tr('无适用兼容后端')
            : direct
              ? tr('应用初始化')
              : tr('系统初始化')
    return [
      '<strong class="mono">' + esc(n) + '</strong>',
      row(tag(c.backend ?? tr('未绑定'), c.backend === 'Native' ? 'green' : ''), variant ? tag(variant) : ''),
      c.native ? tr('已适配') : '—',
      explain('HAL'),
      explain('LL'),
      c.declared || c.pin_free_timer
        ? input(pick, n, {
            ...local,
            title: n + ' · ' + tr('后端'),
            choices: [choice, ...possible],
            placeholder: tr('不绑定'),
            disabled: restricted || (!possible.length && pick[n] === choice),
          })
        : '—',
      esc(status),
      tag(c.physical ?? 'UNKNOWN', 'amber'),
    ]
  })
  const assigned = assignments()
  const pending = Object.keys(pick).some((n) => {
    const value = checks[n]?.[pick[n]]
    return (
      ['HAL', 'LL'].includes(pick[n]) &&
      (value?.status !== 'CANDIDATE' || (value.transfer_grants > 0 && !draft.transfer))
    )
  })
  const changes = assigned.length > 0 || !!report?.backends?.selection
  return panel(
    tr('按控制器选择后端'),
    stack(
      restricted
        ? note(tr('当前使用 Protected 或 MPU。厂商直调和轮询桥接尚未通过隔离验证，保持 Native。'), 'warn')
        : note(
            tr(
              'Standard 可按实例混用。启用初始化时使用已适配的轮询接口，关闭初始化时由应用直接调用厂商代码。两者均不接管系统中断和 DMA。',
            ),
          ),
      row(
        field(tr('显示范围'), draft, 'scope', {
          local: true,
          render: true,
          choices: ['selected', 'optional', 'all'],
          choiceLabels: { selected: tr('工程实例'), optional: tr('含可选扩展'), all: tr('全部控制器') },
        }),
        field(tr('厂商后端所有者'), draft, 'owner', { ...local, choices: names(), disabled: restricted }),
      ),
      table(
        [tr('控制器'), tr('当前'), 'Native', 'HAL', 'LL', tr('拟选后端'), tr('条件'), tr('实板')],
        rows,
        tr('请在引脚与外设页添加实例，或查看可选扩展。'),
      ),
      restricted
        ? ''
        : toggle(
            tr('移交所选控制器的独占授权'),
            draft,
            'transfer',
            tr('仅移除当前所有者的对应原生独占授权。其他应用冲突由 CLI 拒绝。'),
            local,
          ),
      row(
        ...assigned.map((v) => tag(v)),
        btn(assigned.length ? tr('选择本地 Cube 包并预览') : tr('预览移除绑定'), preview, {
          id: 'backend-plan',
          kind: 'soft',
          disabled: restricted || !changes || pending,
        }),
      ),
      !restricted && pending ? note(tr('请移交独占授权或调整后端和所有者。'), 'warn') : '',
      !restricted ? detail('backend-checks', tr('逐项试算与拒绝原因'), checks) : '',
      detail('backend-notes', tr('适配限制'), report?.backends?.limitations),
    ),
  )
}
export function migration() {
  const stale = s.dirty || s.sourceDirty
  const current = stamp === s.version && !stale ? report : null
  const button = stale
    ? btn(tr('保存配置'), () => s.command('save'), { kind: 'soft' })
    : btn(tr('重新评估'), assessProject, { kind: 'soft', id: 'assess-project' })
  return stack(
    panel(
      tr('工程适用性'),
      current
        ? audit(current)
        : note(stale ? tr('保存配置后可评估当前工程。') : tr('请读取当前工程配置及制品证据。')),
      tools(button),
    ),
    current?.backends?.controllers ? tableView(current.backends.controllers) : '',
    current ? review() : '',
    current ? detail('assessment', tr('完整评估报告'), current) : '',
  )
}
