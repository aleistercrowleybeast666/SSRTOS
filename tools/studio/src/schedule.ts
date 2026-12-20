import { tr, appearance } from './locale'
import { Json } from './api'
import { bytes, hues, state as s } from './state'
import { action, btn, esc, note, panel, row, stack, stat, tag, tools } from './widgets'

// The verifier orders these fields as interrupted, billed, selected,
// limit flags, deadline mask and release mask. The idle sentinel is 255.
type Sample = [number, number, number, number, number, number]
const pageSize = 32
const idle = 255
const color = (id: number) => (id === idle ? '#87959f' : hues[id % hues.length])

export function dispatchPanel(report?: Json | null): string {
  const area = report?.image?.schedule_trace
  if (!area) return ''
  const badge = tag('SSP1 · ' + bytes(area.bytes))
  const capture = report?.schedule_capture
  if (!capture)
    return panel(
      tr('逐节拍调度记录'),
      note(tr('已预留内核记录区。仿真后可查看运行、计费和分派。实板需另用 ss cycles 短暂停核采集。')),
      badge,
    )
  const entries = (report!.image.applications as Json[]).flatMap((a) =>
    a.threads.map((t: Json) => String(t.name)),
  )
  const name = (id: number) => (id === idle ? tr('空闲') : (entries[id] ?? tr('线程') + ' ' + id))
  const billed = (id: number) => (id === idle ? tr('未计费') : name(id))
  const list = (mask: number) =>
    capture.thread_charges
      .map((_: number, i: number) => i)
      .filter((id: number) => (mask >>> id) & 1)
      .map(name)
      .join('、') || tr('无')
  const cells = capture.timeline as Sample[]
  if (
    !Array.isArray(cells) ||
    cells.length === 0 ||
    cells.length !== capture.count ||
    cells.length > 1024 ||
    cells.some((v) => !Array.isArray(v) || v.length !== 6)
  ) {
    return panel(tr('逐节拍调度记录'), note(tr('缺少可用的逐节拍数据，请重新仿真。'), 'warn'), badge)
  }
  const key = String(capture.raw_sha256)
  if (s.traceDigest !== key) {
    s.traceDigest = key
    s.traceStep = 0
  }
  const step = Math.min(Math.max(0, s.traceStep), cells.length - 1)
  const start = pageSize * Math.floor(step / pageSize)
  const end = Math.min(start + pageSize, cells.length)
  const [interrupted, charged, next, flags, due, releases] = cells[step]
  const move = (index: number) => {
    s.traceStep = index
    s.render()
    document
      .querySelector<HTMLButtonElement>('[data-step="' + (index + 1) + '"]')
      ?.focus({ preventScroll: true })
  }
  const control = (text: string, id: string, to: number) =>
    btn(text, () => move(to), {
      kind: 'small',
      id: 'trace-' + id,
      disabled: to < 0 || to >= cells.length || to === step,
    })
  const legend = [...capture.thread_charges, capture.idle_or_uncharged]
    .map((count, index) => {
      const id = index === capture.thread_charges.length ? idle : index
      return `<span class="trace-key"><i style="background:${color(id)}"></i>${esc(billed(id))}<b>${esc(count)}</b></span>`
    })
    .join('')
  const strip = cells
    .slice(start, end)
    .map(([actor, billedId, chosen, limits, misses], i) => {
      const n = start + i
      const label =
        tr('节拍') +
        ' ' +
        (n + 1) +
        ' · ' +
        name(actor) +
        ' → ' +
        name(chosen) +
        (misses ? ' ' + tr('· 超期') : '') +
        (limits ? ' ' + tr('· 预算耗尽') : '')
      return `<button type="button" class="trace-step" ${action(() => move(n))} data-step="${n + 1}" aria-pressed="${n === step}" aria-label="${esc(label)}" title="${esc(label)}">
      <span><b>${n + 1}</b>${misses ? `<em>${tr('超')}</em>` : ''}${limits ? `<em>${tr('限')}</em>` : ''}</span>
      <i style="background:${color(billedId)}"></i>
      <strong>${esc(billed(billedId))}</strong>
    </button>`
    })
    .join('')
  const details = [
    [tr('运行线程'), name(interrupted)],
    [tr('计费对象'), billed(charged)],
    [tr('随后分派'), name(next)],
    [tr('预算耗尽'), [tr('无'), tr('线程'), tr('应用'), tr('线程与应用')][flags]],
    [tr('超期线程'), list(due)],
    [tr('周期释放'), list(releases)],
  ]
  return panel(
    tr('逐节拍调度记录'),
    stack(
      `<div class="overview-stats three" data-id="trace-summary">${stat(tr('已提交节拍'), capture.count + ' / ' + capture.capacity, capture.pending ? tr('另有一条尚未提交') : tr('来自仿真内存快照'))}${stat(tr('节拍后切换'), String(capture.tick_switches), tr('预算耗尽') + ' ' + capture.exhaustion_events + ' ' + tr('次'))}${stat(tr('超期事件'), String(capture.deadline_events), tr('周期释放') + ' ' + capture.released_jobs + ' ' + tr('次'))}</div>`,
      capture.deadline_events
        ? note(tr('检测到未按期完成的工作。请核对是否属于预期测试负载。超期按线程分别计数。'), 'warn')
        : '',
      `<div class="trace-legend">${legend}</div>`,
      row(
        tag(
          appearance.language === 'en' ? `Ticks ${start + 1}–${end}` : `第 ${start + 1}–${end} 个节拍`,
        ),
        tools(
          control(tr('首条'), 'first', 0),
          control(tr('上页'), 'previous', start - pageSize),
          control(tr('下页'), 'next', end),
          control(tr('末条'), 'last', cells.length - 1),
        ),
      ),
      `<div class="trace-strip" data-id="trace-strip">${strip}</div>`,
      `<section class="trace-selection" aria-live="polite" data-id="trace-detail"><b>${tr('节拍')} ${step + 1}</b>
        <dl>${details.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl></section>`,
      note(
        tr(
          '色条表示计费对象。选择节拍查看分派与事件。“超”表示线程超期，“限”表示预算耗尽。仿真没有测量硬件耗时。',
        ),
      ),
    ),
    badge,
  )
}
