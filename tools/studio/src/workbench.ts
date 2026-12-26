import { Json, request } from './api'
import { tr } from './locale'
import { state as s, showError, log } from './state'
import { bind, esc, note, row, tag } from './widgets'

export function studio(action: string, data: Json = {}, options: { choose?: boolean; apply?: boolean } = {}) {
  return request<Json | null>('studio', { action, data, ...options })
}

export async function task(label: string, job: () => Promise<void>) {
  if (s.busy) return
  const prior = s.error
  s.busy = label
  s.error = s.notice = s.toast = ''
  s.status()
  try {
    await job()
    if (s.dirty && !s.error) s.error = prior
  } catch (e) {
    showError(e)
    log(s.error)
  } finally {
    s.busy = ''
    s.render()
  }
}

export function detail(id: string, label: string, text: unknown, open = false) {
  if (text == null || text === '') return ''
  const value = typeof text === 'string' ? text : JSON.stringify(text, null, 2)
  return `<details class="desk-detail" data-id="${esc(id)}" ${open ? 'open' : ''}><summary>${esc(label)}</summary><pre>${esc(value)}</pre></details>`
}
export function stateTag(text: string, label = '') {
  return tag(
    (label ? label + ' · ' : '') + (text || 'UNKNOWN'),
    ['PASS', 'MATCH', 'FOUND'].includes(text) ? 'green' : text === 'FAIL' ? 'failed' : 'amber',
  )
}
export function layoutChoice() {
  return `<label class="sdk-layout"><input type="checkbox" data-key="sharedSdk" ${s.sharedSdk ? 'checked' : ''} ${bind(
    (el) => {
      s.sharedSdk = (el as HTMLInputElement).checked
    },
    true,
  )}><span>${tr('共享 SDK')}</span><small>${s.sharedSdk ? tr('迁移时需要注册相同版本') : tr('默认随工程复制源码和依赖')}</small></label>`
}
export function audit(info: Json, selected?: string) {
  const display = (mode: string) => {
    const proposal = info[mode.toLowerCase()] ?? {}
    const m =
      selected && proposal.templates?.[selected]
        ? { ...proposal, starter: proposal.templates[selected] }
        : proposal
    const options = Object.values<Json>(proposal.templates ?? {}).filter(
      (v) => v.status === 'PASS' && v.template !== m.starter?.template,
    )
    const status = m.starter?.status ?? m.configuration ?? 'UNKNOWN'
    const issues = [
      ...new Set<string>(
        [...(m.reasons || []), ...(m.starter?.reasons || []), m.starter?.reason].filter(Boolean),
      ),
    ]
    return `<div class="mode-card" data-mode="${mode}">
      ${row('<b>' + mode + '</b>', stateTag(status, m.starter ? tr('模板配置') : tr('工程配置')))}
      ${m.starter?.template ? '<code>' + esc(m.starter.template) + '</code>' : ''}
      ${options.length && status === 'FAIL' ? row(...options.map((v) => stateTag(v.status, v.template))) : ''}
      <p>${m.adapter ? tr('已安装平台适配') : tr('缺少适用的构建适配')}</p>
      ${issues.length ? '<ul>' + issues.map((issue) => '<li>' + esc(issue) + '</li>').join('') + '</ul>' : ''}
      ${m.starter?.grants ? detail('grants-' + mode, tr('生成的授权'), m.starter.grants) : ''}
    </div>`
  }
  return `<div class="stack eligibility">
      ${row(
        '<strong class="mono">' + esc(info.part) + '</strong>',
        tag(info.recognized ? tr('已识别') : tr('未识别'), info.recognized ? 'green' : 'amber'),
        info.tier === 'cubemx_standard'
          ? tag(tr('CubeMX 标准适配'), 'amber')
          : info.tier === 'unsupported_mpu'
            ? tag(tr('非 Cortex-M'), 'failed')
            : '',
        info.cpu ? tag(info.cpu) : '',
        info.package ? tag(info.package) : '',
        info.tier === 'cubemx_standard'
          ? tag(tr('MPU 未适配'))
          : info.mpu != null
            ? tag(info.mpu ? 'MPU' : tr('无 MPU'))
            : '',
        info.budget_timer ? tag(tr('预算时钟') + ' · ' + info.budget_timer[0]) : '',
      )}
      <div class="mode-pair">${display('Standard')}${display('Protected')}</div>
      ${row(stateTag(info.artifact?.status, tr('目标制品')), stateTag(info.protected_evidence?.status, tr('Protected 制品证据')), stateTag(info.physical?.status, tr('实板')))}
      ${info.target_identity ? row(stateTag(info.target_identity.status, tr('生成配置摘要'))) : ''}
      ${info.target_identity?.status === 'UNKNOWN' ? note(tr('此旧配置没有目标摘要。请对照本地 CubeMX 核对料号、封装和链接区域。'), 'warn') : ''}
      ${info.artifact?.reason ? note(info.artifact.reason, 'warn') : ''}
      ${info.inventory_error ? note(info.inventory_error, 'warn') : ''}
      ${info.source === 'IOC' ? note(tr('结果仅覆盖选中的设备。原工程的任务、回调与中间件不会自动移植。')) : note(tr('适配、配置、制品和板卡分别核对。未验证时不会自动切换运行模式。'))}
    </div>`
}
