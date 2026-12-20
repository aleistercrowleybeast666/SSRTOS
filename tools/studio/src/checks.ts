import type { Json, Reply } from './api'
import { tr, appearance } from './locale'
import { esc, note, panel, row, stack, table, tag } from './widgets'

// The CLI owns dependency rules. Never infer a PASS from exit code 0 or
// aggregate unrelated project/board checks into the artifact verdict.
const states = ['FAIL', 'UNKNOWN', 'PASS', 'N/A'] as const
type CheckState = (typeof states)[number]
type Check = { id: string; scope: string; status: CheckState; detail: string }
type Verification = {
  status: CheckState
  scope: string
  scopes?: Record<string, CheckState>
  checks: Check[]
}

function isState(s: unknown): s is CheckState {
  return typeof s === 'string' && states.some((v) => v === s)
}

function checksFrom(value: Json | undefined): Verification | undefined {
  if (!value || !isState(value.status) || !Array.isArray(value.checks)) return
  if (
    !value.checks.length ||
    !value.checks.every(
      (c: Json) =>
        c &&
        typeof c.id === 'string' &&
        c.id.length &&
        typeof c.scope === 'string' &&
        c.scope.length &&
        isState(c.status) &&
        typeof c.detail === 'string',
    )
  )
    return
  const scope = value.scope
  if (!['artifact', 'operation'].includes(scope)) return
  // The CLI chooses applicability. All schema-1 rows must still be present.
  const fields: Record<string, string[]> = {
    artifact: ['configuration', 'image', 'partitions', 'protected_policy', 'lean', 'impact', 'simulation'],
    platform: ['hardware', 'budget_overrun_bound'],
    project: ['declared_supply', 'job_deadlines'],
  }
  const checks: Check[] = value.checks
  if (new Set(checks.map((c) => c.id)).size !== checks.length) return
  if (scope === 'artifact') {
    if (value.schema !== 1 || !value.scopes || Array.isArray(value.scopes)) return
    for (const [group, keys] of Object.entries(fields)) {
      if (!keys.every((id) => checks.some((c) => c.scope === group && c.id === id))) return
    }
    if (checks.some((c) => !Object.hasOwn(fields, c.scope))) return
  } else if (checks.some((c) => c.scope !== 'operation')) return
  const scopes: Record<string, unknown> = value.scopes ?? { [scope]: value.status }
  if (scopes[scope] !== value.status) return
  for (const name of scope === 'artifact' ? Object.keys(fields) : [scope]) {
    const local = checks.filter((c) => c.scope === name)
    const aggregate = states.find((state) => local.some((c) => c.status === state))
    if (!aggregate || aggregate !== scopes[name]) return
  }
  return { status: value.status, scope, scopes: value.scopes, checks: value.checks }
}

export function hasArtifactReport(data: Json): boolean {
  return checksFrom(data.verification)?.scope === 'artifact'
}

export function reviewStatus(data: Json): CheckState {
  return checksFrom(data.verification)?.status ?? 'UNKNOWN'
}

export function matchesImage(result: Json, report: Json): boolean {
  return (
    hasArtifactReport(result) &&
    hasArtifactReport(report) &&
    result.project === report.project &&
    result.mode === report.mode &&
    result.simulation === report.simulation &&
    result.image === report.image.outcome &&
    reviewStatus(result) === reviewStatus(report) &&
    ['elf_sha256', 'bin_sha256'].every(
      (key) =>
        typeof result[key] === 'string' &&
        /^[a-f0-9]{64}$/.test(result[key]) &&
        result[key] === report.image[key],
    )
  )
}

export function failedChecks(reply?: Partial<Reply>): Json {
  const v = reply?.verification ?? reply?.error?.verification ?? reply?.data?.verification
  // Never retain a stale success after a failed command.
  return { verification: v?.status === 'FAIL' || v?.status === 'UNKNOWN' ? v : undefined }
}

function badge(value: CheckState) {
  const colors = { PASS: 'green', FAIL: 'failed', UNKNOWN: 'amber', 'N/A': '' }
  return tag(value, colors[value])
}

function scopeName(scope: string): string {
  switch (scope) {
    case 'artifact':
      return tr('构建检查')
    case 'platform':
      return tr('硬件平台')
    case 'project':
      return tr('项目假设')
    case 'operation':
      return tr('当前操作')
    default:
      return scope
  }
}

// Translate only exact, known CLI descriptions. Custom, new or diagnostic
// text stays verbatim. The original English string is always in the tooltip.
const descriptions = new Map<string, string>([
  ['exact order code, package, flash and errata', '完整订货型号、封装、Flash 容量和勘误'],
  ['power, SWD and reset clock', '电源、SWD 和复位时钟'],
  ['alternate functions and safe output state', '引脚复用和安全输出状态'],
  ['interrupt nesting and context register integrity', '中断嵌套和上下文寄存器完整性'],
  ['DMA domain and cache maintenance', 'DMA 可达范围和缓存维护'],
  ['fault recovery and deadline measurements', '故障恢复和截止时间测量'],
  [
    'Validated target capabilities, static resources, permissions and topology',
    '目标能力、静态资源、权限和连接拓扑',
  ],
  [
    'Independent ELF and load image inspection for this configuration',
    '按当前配置独立检查 ELF 和装载映像',
  ],
  [
    'Application flash, RAM, stack and independently linked binary boundaries',
    '应用的 Flash、RAM、栈和独立链接边界',
  ],
  [
    'Compiler, O0, no LTO, invocation audit and pinned runtime library identities',
    '编译器、O0、禁用 LTO、实际调用参数和运行库指纹',
  ],
  ['Lean model, configuration and transitive axiom checks', 'Lean 模型、配置和传递公理检查'],
  [
    'Dependency scope and global checks, full review without a usable baseline',
    '检查依赖关系和全局约束。没有可用基线时全量复查',
  ],
  ['Configured simulator run and expected termination', '运行配置指定的仿真并核对退出结果'],
  [
    'Match a separate hardware record by MCU, configuration and ELF digest',
    '需另用 MCU、配置和 ELF 摘要匹配实板记录',
  ],
  [
    'Physical delay bound needs timing assumptions for the selected board',
    '物理延迟上界需提供所选板卡的时间假设',
  ],
  ["Demand vs supply under the project's stated bounds only", '按项目声明的上界比较需求和 CPU 供给'],
  [
    'Actual WCET, arrivals, devices and interference belong to system integration',
    '实际 WCET、任务到达、设备和干扰由系统集成方验证',
  ],
])

function detail(text: string) {
  const translated = appearance.language === 'zh-CN' ? descriptions.get(text) : undefined
  return translated ? `<span title="${esc(text)}">${esc(translated)}</span>` : esc(text)
}

export function scopeResults(pairs: [string, unknown][]) {
  return `<div class="scope-results">${pairs
    .map(([name, value]) => row(`<span>${esc(name)}</span>`, badge(isState(value) ? value : 'UNKNOWN')))
    .join('')}</div>`
}

export function checkSummary(data: Json) {
  const v = checksFrom(data.verification)
  return row(esc(scopeName(v?.scope ?? 'artifact')), badge(v?.status ?? 'UNKNOWN'))
}

export function checkDetails(source: Json) {
  const v = checksFrom(source.verification)
  if (!v)
    return row(
      badge('UNKNOWN'),
      note(tr('当前没有可读取的逐项结果。请检查命令输出并重新构建或复核。'), 'warn'),
    )
  const scopes = [...new Set([v.scope, ...v.checks.map((c) => c.scope)])]
  const items: [string, unknown][] = scopes.map((name) => [
    scopeName(name),
    name === v.scope ? v.status : v.scopes?.[name],
  ])
  const checks = scopes.flatMap((name) =>
    v.checks
      .filter((c) => c.scope === name)
      .sort((a, b) => states.indexOf(a.status) - states.indexOf(b.status)),
  )
  return stack(
    `<div data-id="verification-summary">${scopeResults(items)}</div>`,
    v.scope === 'artifact'
      ? note(
          tr(
            '总结果只汇总当前构建所需的检查。UNKNOWN 表示证据不足，N/A 表示本配置不涉及。实板行为与应用逻辑需要各自的证据。',
          ),
        )
      : '',
    `<div data-id="verification-checks">${table(
      [tr('结果'), tr('适用范围'), tr('检查项'), tr('判据与证据')],
      checks.map((c) => [badge(c.status), esc(scopeName(c.scope)), esc(c.id), detail(c.detail)]),
    )}</div>`,
  )
}

function portDetails(title: string, id: string, body: string) {
  return `<details data-id="${id}"><summary>${esc(title)}</summary>${body}</details>`
}

function portItems(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item) => typeof item === 'string') : []
}

function portFlags(capabilities: Json) {
  const labels = (v: unknown) => (v === true ? tr('是') : v === false ? tr('否') : 'UNKNOWN')
  const entries: [string, Json][] = Object.entries(capabilities.checks ?? {})
  // Static status belongs only to the declared port. Never promote it to a
  // hardware result or treat a missing required capability as a pass.
  const complete =
    entries.some(([, c]) => c?.status === 'PASS') &&
    entries.every(
      ([, c]) => isState(c?.status) && c.status !== 'FAIL' && (!c.required || c.status === 'PASS'),
    )
  const status = capabilities.status === 'PASS' && !complete ? 'UNKNOWN' : capabilities.status
  const timer = capabilities.budget_timer
  const devices = portItems(capabilities.active_devices)
  const body = stack(
    row(tag(capabilities.scope), tag(capabilities.mode)),
    timer
      ? row(
          esc(tr('预算定时器')),
          tag(
            `${timer.name} CH${timer.channel} · IRQ ${timer.irq} · ${timer.bits} bit · ${timer.clock_hz} Hz`,
          ),
          tag(timer.active == null ? 'UNKNOWN' : timer.active ? tr('已启用') : tr('未启用')),
        )
      : '',
    devices.length ? row(esc(tr('启用设备')), ...devices.map((name) => tag(name))) : '',
    table(
      [tr('检查项'), tr('结果'), tr('支持'), tr('必需'), tr('启用'), tr('依据')],
      entries.map(([id, c]) => [
        esc(id),
        badge(isState(c?.status) ? c.status : 'UNKNOWN'),
        labels(c?.supported),
        labels(c?.required),
        labels(c?.active),
        esc(c?.source),
      ]),
    ),
  )
  return { status, html: portDetails(tr('平台检查项'), 'target-checks', body) }
}

function portImpact(data: Json) {
  const impact = data.port_impact
  if (!impact) return ''
  return portDetails(
    tr('移植变更'),
    'port-impact',
    stack(
      row(tag(impact.baseline), tag(impact.review)),
      table(
        [tr('复查依据'), tr('复查范围')],
        [
          [tr('输入变化'), esc(portItems(impact.changed).join(', ') || '—')],
          [tr('待复查项'), esc(portItems(impact.repeat).join(', ') || '—')],
        ],
      ),
      note(tr('复查项只依据移植配置变化，仍需单独检查源码和固件。')),
    ),
  )
}

export function portReview(data: Json) {
  const cap = data.capabilities
  const flags = cap?.schema === 1 ? portFlags(cap) : undefined
  const hardware = cap && cap.hardware_status !== data.hardware_status ? 'UNKNOWN' : data.hardware_status
  const missing = [...portItems(data.missing), ...portItems(data.differences)]
  const bench = portItems(data.requires_bench)
  const valid = data.configuration_valid
  const summary = scopeResults([
    [tr('配置检查'), valid === true ? 'PASS' : valid === false ? 'FAIL' : 'UNKNOWN'],
    [tr('静态适配'), flags?.status],
    [tr('实板状态'), hardware],
  ])
  return `<div data-id="port-review">${panel(
    tr('移植结果'),
    stack(
      `<div data-id="port-summary">${summary}</div>`,
      note(tr('静态检查覆盖已声明的移植条件。实板运行和时间上界需要独立证据。')),
      missing.length
        ? table(
            [tr('移植待处理项')],
            missing.map((text) => [detail(text)]),
          )
        : '',
      flags?.html ?? '',
      portImpact(data),
      bench.length
        ? portDetails(
            tr('实板核对项'),
            'board-steps',
            `<ul>${bench.map((text) => `<li>${detail(text)}</li>`).join('')}</ul>`,
          )
        : '',
    ),
  )}</div>`
}
