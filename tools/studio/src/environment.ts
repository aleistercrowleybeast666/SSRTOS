import { Json } from './api'
import { tr } from './locale'
import { state as s, model, info, log } from './state'
import { btn, esc, field, grid, note, panel, row, stack, tag, tools } from './widgets'
import { studio, task, stateTag, detail } from './workbench'

let toolsFound: Json | null = null,
  library: Json | null = null,
  sdk: Json | null = null
let entry = { id: '' },
  checkedFor = ''
const short = (hash: string) => esc(hash?.slice(0, 12))
const versions = (pin?: Json) => (pin?.release || '') + ' · ' + short(pin?.snapshot || '')
function scope(current: boolean) {
  return current ? s.path + '@' + s.version : 'home'
}
async function read(current: boolean) {
  const mcu = current && model()?.hardware.mcu?.startsWith('STM32') ? model().hardware.mcu : undefined
  const target = scope(current)
  const environment = await studio('tools', mcu ? { mcu } : {})
  const libraryResult = await studio('sdk-list')
  const pin = current && !s.dirty ? await studio('sdk-status') : null
  if (target !== scope(current)) return
  toolsFound = environment
  library = libraryResult
  sdk = pin
  entry.id = pin?.rollback?.[0]?.entry || ''
  checkedFor = target
}
export const detect = (current: boolean) => task(tr('检测工具链'), () => read(current))
function install(component: string, current: boolean) {
  return task(tr('安装工具'), async () => {
    const payload = { component }
    const plan = await studio('install', payload)
    if (!plan || plan.occupied) throw new Error(tr('目标目录已存在，请先检查现有安装。'))
    const lines = [
      plan.package,
      plan.source,
      plan.provenance,
      'SHA-256 · ' + plan.sha256,
      plan.destination,
      plan.additional_targets?.join(', '),
      tr('请先阅读上游许可。将联网安装到工具目录，不修改系统 PATH。'),
    ]
    if (!(await s.confirm(tr('安装工具'), lines.filter(Boolean).join('\n\n'), tr('下载并安装')))) return
    const installed = await studio('install', { ...payload, review: plan.review }, { apply: true })
    if (!installed?.applied) throw new Error(tr('操作未完成'))
    s.doctor = null
    await read(current)
    log(plan.package + ' · ' + plan.destination)
    info(tr('已安装，请核对下方检测结果。'))
  })
}
function sdkChange(operation: string, current: boolean) {
  return task(tr('管理 SDK'), async () => {
    const params = operation === 'sdk-rollback' ? { entry: entry.id } : {}
    const plan = await studio(operation, params)
    if (!plan) return
    if (operation !== 'sdk-register') {
      const changes = plan.comparison?.changed_files
      const list = Array.isArray(changes)
        ? changes.map((x: any) => (typeof x === 'string' ? x : JSON.stringify(x)))
        : Object.keys(changes || {})
      const description = [
        versions(plan.from) + ' → ' + versions(plan.to),
        tr('变更文件') + ' · ' + list.length,
        list.slice(0, 24).join('\n'),
        list.length > 24 ? '…' : '',
        tr('切换后请重新构建和验证。用户修改不会被覆盖。'),
      ]
      if (!(await s.confirm(tr('切换工程 SDK'), description.filter(Boolean).join('\n\n'), tr('切换版本'))))
        return
      const applied = await studio(operation, { ...params, review: plan.review }, { apply: true })
      if (!applied?.applied) throw new Error(tr('操作未完成'))
      s.report = s.impact = s.verified = s.observation = s.last = s.checkError = null
      s.version++
    }
    await read(current)
    info(tr('SDK 记录已更新'))
  })
}
function setup(current: boolean) {
  if (!toolsFound || scope(current) !== checkedFor) return ''
  const host = toolsFound
  return stack(
    row(
      tag(host.rust_target),
      stateTag(host.target_installed ? 'FOUND' : 'MISSING', tr('目标库')),
      tag(
        host.standard_tools_present ? tr('基础工具齐全') : tr('缺少构建工具'),
        host.standard_tools_present ? 'green' : 'amber',
      ),
      tag(
        host.protected_versions_match ? tr('Protected 版本匹配') : tr('Protected 版本待核对'),
        host.protected_versions_match ? 'green' : 'amber',
      ),
    ),
    '<p class="desk-path">' + esc(host.directory) + '</p>',
    '<div class="component-list">' +
      host.components
        .map(
          (item: Json) => `
        <div class="tool-item"><div>${stateTag(item.state)}<strong>${esc(item.name)}</strong></div>
          <div><b>${esc(item.version || item.package)}</b>
          <code>${esc(item.path || item.destination)}</code>
          ${item.note ? '<p>' + esc(item.note) + '</p>' : ''}
          ${item.missing?.length ? '<p>' + esc(item.missing.join(', ')) + '</p>' : ''}
          ${detail('item-' + item.name, tr('来源和摘要'), [item.source, item.provenance, item.sha256].join('\n'))}</div>
          ${item.install && item.state !== 'FOUND' ? btn(tr('安装工具'), () => install(item.name, current), { id: 'install-' + item.name, kind: 'soft small' }) : ''}
        </div>`,
        )
        .join('') +
      '</div>',
    note(tr('只检查宿主工具。编译参数、库身份和最终制品需在构建时验证。')),
  )
}
export function environment(current = true) {
  const active = scope(current) === checkedFor
  const saved = current && active && !s.dirty ? sdk : null
  const past: Json[] = saved?.rollback || []
  return stack(
    panel(
      tr('工具链'),
      setup(current),
      btn(tr('检测工具链'), () => detect(current), { id: 'find-tools', kind: 'primary', icon: 'search' }),
      tr('优先复用已有工具。按需安装，独立于工程源码。'),
    ),
    panel(
      tr('管理 SDK'),
      stack(
        current && s.dirty ? note(tr('请先保存工程。'), 'warn') : '',
        saved
          ? stack(
              row(tag(saved.layout), tag(saved.status), '<code>' + esc(versions(saved.pin)) + '</code>'),
              '<code class="desk-path">' + esc(saved.sdk) + '</code>',
              saved.changes?.length ? detail('local-changes', tr('本地修改'), saved.changes, true) : '',
              note(saved.evidence_reuse, saved.compatible_cli === false ? 'warn' : ''),
              saved.pin
                ? tools(
                    btn(tr('选择版本并比较'), () => sdkChange('sdk-upgrade', current), { id: 'sdk-upgrade' }),
                    past.length
                      ? field(tr('回退记录'), entry, 'id', {
                          local: true,
                          choices: past.map((p) => p.entry),
                          choiceLabels: Object.fromEntries(
                            past.map((p) => [p.entry, versions(p.pin) + ' · ' + p.entry.slice(0, 10)]),
                          ),
                        })
                      : '',
                    past.length
                      ? btn(tr('预览回退'), () => sdkChange('sdk-rollback', current), { id: 'sdk-rollback' })
                      : '',
                  )
                : '',
            )
          : '',
        active && library
          ? stack(
              ...library.registered.map((p: Json) =>
                row(
                  tag(p.active ? tr('当前工具') : tr('已注册')),
                  '<code>' + esc(versions(p.identity)) + '</code>',
                  '<span class="desk-path">' + esc(p.sdk) + '</span>',
                ),
              ),
              library.unavailable?.length
                ? detail('unused-kits', tr('不可用的版本'), library.unavailable)
                : '',
            )
          : '',
        note(tr('注册只记录本机位置。切换锁定版本需明确选择并核对变更。')),
      ),
      btn(tr('注册已有 SDK'), () => sdkChange('sdk-register', current), { id: 'register-sdk', icon: 'open' }),
    ),
  )
}
