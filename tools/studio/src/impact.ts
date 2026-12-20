import type { Json } from './api'
import { tr } from './locale'
import { esc, note, panel, row, stack, table, tag } from './widgets'

function label(review: string) {
  switch (review) {
    case 'full':
      return tr('全量复查')
    case 'dependency_closure':
      return tr('检查依赖范围')
    case 'global_checks_only':
      return tr('全局检查')
    default:
      return 'UNKNOWN'
  }
}

function strings(items: unknown): items is string[] {
  return Array.isArray(items) && items.every((v) => typeof v === 'string' && v.length > 0)
}

function list(items: unknown) {
  if (!strings(items)) return 'UNKNOWN'
  return items.map((v) => tag(v)).join(' ') || '—'
}

function evidence(impact: Json) {
  const reuse = impact.reuse
  if (!reuse) return ''
  if (reuse.scope !== 'isolated_application_load_facts')
    return note(tr('本工具无法识别证据复用范围。'), 'warn')
  const candidates = reuse.candidates
  const used = reuse.reused
  const records = reuse.records
  // Keep invalid or partial records from turning an estimate into a reuse claim.
  const valid =
    strings(candidates) &&
    strings(used) &&
    Array.isArray(records) &&
    used.length === records.length &&
    new Set(used).size === used.length &&
    used.every(
      (name) =>
        candidates.includes(name) &&
        records.some(
          (record) =>
            record?.app === name &&
            record.facts?.partition &&
            /^[0-9a-f]{64}$/.test(record.elf_sha256) &&
            /^[0-9a-f]{64}$/.test(record.bin_sha256),
        ),
    ) &&
    (used.length === 0
      ? impact.evidence_reused === false
      : impact.evidence_reused === true &&
        impact.kind === 'post_link' &&
        impact.baseline_intact === true)
  return `<div data-id="impact-reuse">${stack(
    row(tag(tr('装载与静态栈参数'))),
    table(
      [tr('复查依据'), tr('应用或文件')],
      [
        [tr('复用候选'), list(candidates)],
        [tr('本次已复用'), valid ? list(used) : 'UNKNOWN'],
      ],
    ),
    note(tr('仅可复用通过检查的应用装载量和静态栈配置。每次都需重建、检查最终映像并运行规定的 Lean 验证。')),
    !valid ? note(tr('复用记录不完整或不一致，请重新检查。'), 'warn') : '',
    valid && typeof reuse.reason === 'string' ? note(reuse.reason) : '',
    valid && records.length
      ? `<details><summary>${tr('查看复用记录')}</summary><pre>${esc(JSON.stringify(records, null, 2))}</pre></details>`
      : '',
  )}</div>`
}

export function incrementalImpact(impact?: Json) {
  if (!impact) return ''
  const kind =
    impact.kind === 'post_link'
      ? tr('链接后结果')
      : impact.kind === 'pre_build_estimate'
        ? tr('构建前估计')
        : 'UNKNOWN'
  const graph = Array.isArray(impact.graph) ? impact.graph.filter(strings) : []
  const changes = [
    [tr('直接变动'), list(impact.direct)],
    [tr('新增的应用'), list(impact.added)],
    [tr('移除的应用'), list(impact.removed)],
    [tr('接口影响'), list(impact.interface_affected)],
    [tr('资源与时间影响'), list(impact.resource_time_affected)],
    [tr('复查范围'), list(impact.affected)],
    [tr('未检测到依赖'), list(impact.outside_detected_scope)],
    [tr('全局检查原因'), list(impact.global_reasons)],
  ]
  const inputs = [
    [tr('输入变化'), list(impact.changed_project_inputs)],
    [tr('SDK 输入变化'), list(impact.changed_sdk_inputs)],
    [tr('生成文件变化'), list(impact.changed_generated_inputs)],
    [tr('必须执行的检查'), list(impact.mandatory_checks)],
  ]
  if (impact.kind === 'post_link')
    changes.push(
      [tr('映像已变'), list(impact.changed_component_images)],
      [tr('映像稳定'), list(impact.unchanged_component_images)],
    )
  const titles = [tr('复查依据'), tr('应用或文件')]
  return `<div data-id="impact-summary">${panel(
    tr('增量影响'),
    stack(
      row(
        tag(kind),
        tag(label(impact.review), 'amber'),
        tag(impact.baseline_intact === true ? tr('基线完整') : tr('无可靠基线')),
      ),
      table(titles, changes),
      `<details data-id="impact-inputs"><summary>${tr('输入与必查项')}</summary>${table(titles, inputs)}</details>`,
      evidence(impact),
      graph.length
        ? `<details><summary>${tr('应用依赖图')}</summary>${table(
            [tr('源'), tr('依赖方'), tr('关系')],
            graph.map((edge: string[]) => edge.map(esc)),
          )}</details>`
        : '',
      note(tr('即使映像未变，也需重新检查共享资源和集成环境。不会自动复用历史安全结论。')),
    ),
  )}</div>`
}
