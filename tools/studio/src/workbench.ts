import { Json, request } from './api'
import { tr } from './locale'
import { state as s, showError, log } from './state'
import { bind, esc, note, row, stack, tag } from './widgets'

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
export function modeLabels(): Record<string, string> {
  return {
    unavailable: tr('当前无法搭载'),
    standard_only: tr('仅 Standard'),
    standard_protected: 'Standard + Protected',
  }
}

export function evidenceLabels(): Record<string, string> {
  return {
    starter: tr('起步配置可用'),
    linked: tr('独立起步镜像已核对'),
    grouped: tr('同组四项软件已比对'),
    board: tr('本型号有历史实板记录'),
  }
}

function stockSupport(info: Json): string {
  const stock = info.classification
  if (!stock?.key) return ''
  const history = stock.historical_reference
  const reasons: Record<string, string> = {
    below_minimum_memory: tr('小于 4 KiB 的最小内存要求。'),
    thumb1_port: tr('该 Cortex-M0 端口仅提供 Standard。'),
    second_core: tr('未覆盖此型号的第二核心启动和共享资源隔离。'),
    pmsav8_port: tr('尚未适配该 M55 的引导、内存保护和计时器。'),
    f1_compare: tr('当前 F1 端口缺少符合要求的 MPU 和 32 位预算比较组合。'),
    f3_mpu: tr('此型号的 MPU 和预算比较组合尚未适配。'),
    l1_compare: tr('此型号的 MPU 和预算比较组合尚未适配。'),
    protected_starter_memory: tr('当前料号没有适合该容量的 Protected 起步布局。'),
    protected_image_overflow: tr('32 KiB Flash 放不下当前 Protected 起步镜像。'),
    port_identity_mismatch: tr('核对芯片、数据库及设备头版本。'),
    no_tim2: tr('此型号缺少适用的 32 位 TIM2。'),
    timer_width: tr('该端口没有已适配的 32 位预算计时器。'),
    no_reviewed_binding: tr('尚未核实该料号的 MPU 和预算计时器组合。'),
  }
  const boot: Record<string, string> = {
    cm7_only_bcm4_off: tr('仅主核 M7。需从复位起保持 M4 停止，并满足 BCM7=1、BCM4=0。工具不会改写选项字节。'),
    cm4_only_ese_off: tr('仅主核 M4。需从复位起保持 M0+ 停止且 ESE=0。工具不会改写选项字节。'),
    cm4_only_cpu2_held: tr('仅主核 M4。无线核心必须从复位起保持停止。'),
  }
  const required = boot[info.protected_starter?.secondary_condition]
  const label = modeLabels()[stock.capability ?? (stock.protected_possible ? 'standard_protected' : stock.key)]
  const badges: string[] = stock.evidence ?? (history ? ['board'] : [])
  if (!label) return ''
  return stack(
    row(
      tag(tr('运行能力') + ' · ' + label, stock.protected_possible ? 'green' : 'amber'),
      stock.protected_template ? tag(stock.protected_template) : '',
      info.protected_starter?.tick_hz && stock.protected_possible
        ? tag('Tick · ' + info.protected_starter.tick_hz + ' Hz') : '',
    ),
    badges.length
      ? '<div class="row" data-id="part-evidence">' +
        badges.map((key) => tag(evidenceLabels()[key] ?? key, key === 'board' ? 'green' : '')).join('') +
        '</div>'
      : '',
    stock.evidence_reference && stock.evidence_reference !== info.part
      ? note(tr('目录对应条目') + ' · ' + stock.evidence_reference) : '',
    badges.includes('grouped') ? note(tr('定时器授权、DMA 恢复、分步访问、ADC 窗口仅复用同组软件检查。')) : '',
    reasons[stock.blocker] ? note(reasons[stock.blocker]) : '',
    stock.protected_possible && required ? note(required) : '',
    stock.protected_possible && info.protected_starter?.hardfault_only
      ? note(tr('每个线程需预留 256 字节栈保护区。异常仅报告 HardFault。')) : '',
    stock.protected_possible && info.protected_starter?.single_domain
      ? note(tr('仅限单安全域启动。工具不会改写选项字节。')) : '',
    history
      ? note([tr('历史配置'), history.compiled_as, history.run,
          tr('历史记录仅适用于当时实物、配置和制品。当前板卡仍需单独验证。')].join(' · '))
      : '',
    info.protected_scope === 'reset_cpu_mpu_compare'
      ? note(tr('本适配仅提供处理器、MPU 和专用预算定时器。引脚仅供参考，未开放 Protected 外设。')) : '',
  )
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
          ? tag(tr('复位时钟适配'), 'amber')
          : info.tier === 'unsupported_mpu'
            ? tag(tr('非 Cortex-M'), 'failed')
            : '',
        info.cpu ? tag(info.cpu) : '',
        info.package ? tag(info.package) : '',
        info.tier === 'cubemx_standard'
          ? tag(info.mpu ? 'MPU' : tr('MPU 未适配'))
          : info.mpu != null
            ? tag(info.mpu ? 'MPU' : tr('无 MPU'))
            : '',
        info.budget_timer ? tag(tr('预算时钟') + ' · ' + info.budget_timer[0]) : '',
      )}
      ${stockSupport(info)}
      <div class="mode-pair">${display('Standard')}${display('Protected')}</div>
      ${row(stateTag(info.artifact?.status, tr('目标制品')), stateTag(info.protected_evidence?.status, tr('Protected 制品证据')), stateTag(info.physical?.status, tr('实板')))}
      ${info.target_identity ? row(stateTag(info.target_identity.status, tr('生成配置摘要'))) : ''}
      ${info.target_identity?.status === 'UNKNOWN' ? note(tr('此旧配置没有目标摘要。请对照本地 CubeMX 核对料号、封装和链接区域。'), 'warn') : ''}
      ${info.artifact?.reason ? note(info.artifact.reason, 'warn') : ''}
      ${info.inventory_error ? note(info.inventory_error, 'warn') : ''}
      ${info.source === 'IOC' ? note(tr('结果仅覆盖选中的设备。原工程的任务、回调与中间件不会自动移植。')) : note(tr('适配、配置、制品和板卡分别核对。未验证时不会自动切换运行模式。'))}
    </div>`
}
