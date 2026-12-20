import { tr } from './locale'
import { benchSamples } from './benchmarks'
import { model } from './state'
import { esc, note, stack, table, tag } from './widgets'

// These observations never populate timing assumptions. Each column uses
// its own clock. Keep raw counts available alongside nominal conversions.
export function measurements() {
  const metrics = Object.keys(
    benchSamples[0].cycles,
  ) as (keyof (typeof benchSamples)[number]['cycles'])[]
  const { apps, kernel } = model().system
  const hz = kernel.tick_hz
  const time = (ticks: number | null) =>
    ticks === null || !(hz > 0) ? '—' : String(Number(((ticks * 1000) / hz).toFixed(6))) + ' ms'
  const entries = apps.flatMap((app) =>
    app.threads.map((thread) => [
      esc(app.name) + ' / ' + esc(thread.entry),
      thread.wcet_ticks == null ? tag(tr('未声明')) : esc(thread.wcet_ticks),
      esc(time(thread.wcet_ticks)),
      thread.deadline_ticks ? esc(time(thread.deadline_ticks)) : '—',
    ]),
  )
  return `<div class="time-evidence">
    <details data-id="wcet-input"><summary>${tr('任务 WCET 声明值 ·')} ${esc(hz)} Hz</summary>
    ${stack(
      table([tr('应用 / 线程'), tr('声明 / tick'), tr('标称时长'), tr('相对截止期')], entries),
      note(tr('这里显示当前表单的执行时间假设。验证器按假设检查时限，无法从程序自动推导 WCET。')),
    )}</details>
    <details data-id="bench-samples"><summary>${tr('实板基准 · 实测最大值')}</summary>
    ${stack(
      note(
        tr(
          '以下数据来自三个归档的基准镜像，与当前工程无关。每项采样 32 次。按标称主频换算微秒，未校准时钟。禁止将样本最大值当作 WCET。',
        ),
        'warn',
      ),
      table(
        [tr('区间 / µs'), ...benchSamples.map((b) => b.model + ' · ' + b.mhz + ' MHz')],
        metrics.map((name) => [
          esc(name),
          ...benchSamples.map((b) => {
            const [min, median, max] = b.cycles[name]
            return `<b>${(max / b.mhz).toFixed(3)}</b><small>${min} / ${median} / ${max}</small>`
          }),
        ]),
      ),
      note(
        tr(
          '小字为最小、中位和最大 CPU 周期。Standard · MPU · 1 kHz。区间有重叠，切换可能包含恢复。预算停止只覆盖内核内部处理，不含执行器动作。',
        ),
      ),
      table(
        [tr('芯片'), tr('采样时间 UTC'), tr('ELF 摘要前缀')],
        benchSamples.map((b) => [b.model, b.at, esc(b.elf.slice(0, 16))]),
      ),
    )}</details></div>`
}
