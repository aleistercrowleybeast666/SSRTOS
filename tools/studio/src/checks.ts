import type { Json, Reply } from './api'
import { tr, appearance } from './locale'
import { esc, note, row, stack, table, tag } from './widgets'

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
  const scope = typeof value.scope === 'string' ? value.scope : 'artifact'
  if (!['artifact', 'operation'].includes(scope)) return
  // Never show a green summary for a missing or inconsistent scope.
  const scopes: Record<string, unknown> = value.scopes ?? { [scope]: value.status }
  if (scopes[scope] !== value.status) return
  for (const [name, status] of Object.entries(scopes)) {
    if (status !== 'PASS') continue
    const local = value.checks.filter((c: Check) => c.scope === name)
    if (
      !local.some((c: Check) => c.status === 'PASS') ||
      local.some((c: Check) => c.status === 'UNKNOWN' || c.status === 'FAIL')
    )
      return
  }
  return { status: value.status, scope, scopes: value.scopes, checks: value.checks }
}

export function reviewStatus(data: Json): CheckState {
  return checksFrom(data.verification)?.status ?? 'UNKNOWN'
}

export function matchesImage(result: Json, report: Json): boolean {
  return (
    result.project === report.project &&
    result.mode === report.mode &&
    result.simulation === report.simulation &&
    result.image === report.image.outcome &&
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
    .map(([name, value]) => row(esc(name), badge(isState(value) ? value : 'UNKNOWN')))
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
