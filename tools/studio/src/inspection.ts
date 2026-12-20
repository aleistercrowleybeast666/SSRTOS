import { tr } from './locale'
import { Json } from './api'
import { hex, state as s } from './state'
import { blank, esc, grid, heading, note, panel, row, stack, stat, table, tag } from './widgets'

const labels = (): Record<string, string> => ({
  Ready: tr('就绪'),
  Waiting: tr('等待'),
  Dormant: tr('休眠'),
  Suspended: tr('挂起'),
  Running: tr('运行'),
  Starting: tr('启动中'),
  Stopped: tr('停止'),
  Stopping: tr('停止中'),
  Paused: tr('暂停'),
  Faulted: tr('故障'),
})
const kind = (): Record<number, string> => ({
  0: tr('现场检查失败'),
  3: tr('硬故障'),
  4: tr('内存保护'),
  5: tr('总线错误'),
  6: tr('用法错误'),
  128: tr('线程预算耗尽'),
  129: tr('应用预算耗尽'),
  130: tr('栈帧异常'),
})
const budget = (o: Json) => (o.remaining == null ? '—' : esc(o.remaining) + ' / ' + esc(o.limit))
const code = (v: number) => esc(hex(v))
export function publication(picker: string) {
  const live = s.observation
  const record = s.sim ? s.report?.inspection : live?.inspection
  const actions = row(tag(tr('SSD1 · 只读')), picker)
  const name = tr('线程与故障')
  if (!record?.available)
    return panel(
      name,
      blank(
        s.dirty
          ? tr('保存并重新构建后才能读取对应快照。')
          : s.sim
            ? record
              ? tr('仿真结束时控制台尚未发布快照。')
              : tr('运行 QEMU 或读取已有仿真报告。')
            : tr('在台架连接中选择 cmsis-dap 并读取快照，或切换到仿真结果。'),
      ),
      actions,
    )
  const faults = record.faults as Json[]
  const threads = record.threads as Json[]
  const applications = record.apps as Json[]
  const origin = s.sim ? tr('QEMU · 仿真停止时') : tr('实板读取 ·') + ' ' + live?.observed_utc
  return panel(
    name,
    stack(
      row(
        tag(origin, s.sim ? '' : 'green'),
        tag(tr('发布序号') + ' ' + record.generation),
        tag(tr('时基') + ' ' + record.tick_hz + ' Hz'),
      ),
      grid(
        stat(tr('累计节拍'), record.ticks, tr('空闲') + ' ' + record.idle_ticks + ' ' + tr('拍')),
        stat(tr('线程'), String(threads.length), applications.length + ' ' + tr('个应用')),
        stat(tr('可见故障'), String(faults.length), tr('最近 8 个槽位'), ''),
      ),
      '<div data-id="inspection-threads">' +
        table(
          [
            tr('线程'),
            tr('应用'),
            tr('发布时状态'),
            tr('优先级'),
            tr('栈深 / 分配 B'),
            tr('调入'),
            tr('CPU 拍'),
            tr('预算余量 / 上限'),
            tr('耗尽'),
            tr('超期'),
          ],
          threads.map((t) => [
            esc(t.entry),
            esc(t.app),
            tag(t.current ? tr('运行中') : (labels()[t.state] ?? t.state), t.current ? 'green' : ''),
            esc(t.priority),
            esc(t.observed_bytes) + ' / ' + esc(t.stack_bytes),
            esc(t.switches),
            esc(t.cpu_ticks),
            budget(t),
            esc(t.exhaustions),
            esc(t.missed),
          ]),
        ) +
        '</div>',
      note(
        tr(
          '状态取自控制台发布的瞬间，可能早于读取时刻。栈深取自保存现场的最大观测值，不保证覆盖栈峰值。预算单位为节拍。',
        ),
      ),
      record.saturated ? note(tr('部分 CPU 计数已饱和。'), 'warn') : '',
      heading(tr('应用状态')),
      table(
        [tr('应用'), tr('阶段'), tr('代数'), tr('故障计数'), tr('预算余量 / 上限'), tr('耗尽')],
        applications.map((a) => [
          esc(a.name),
          esc(labels()[a.phase] ?? a.phase),
          esc(a.generation),
          esc(a.faults),
          budget(a),
          esc(a.exhaustions ?? '—'),
        ]),
      ),
      heading(tr('故障记录'), tr('仅显示控制台自身及其获准监督的应用。槽位按新到旧排列。')),
      '<div data-id="inspection-faults">' +
        table(
          [
            tr('槽位'),
            tr('节拍'),
            tr('类别'),
            tr('应用'),
            tr('线程'),
            tr('代数'),
            'PC',
            'SP',
            tr('状态'),
            tr('地址'),
            'EXC_RETURN',
          ],
          faults.map((f) => [
            esc(f.age),
            esc(f.tick),
            esc(kind()[f.kind] ?? f.kind),
            esc(f.app),
            esc(f.entry),
            esc(f.generation),
            code(f.pc),
            code(f.sp),
            code(f.status),
            code(f.address),
            code(f.exception_return),
          ]),
          tr('没有可见的故障记录。'),
        ) +
        '</div>',
      row(
        tag('SHA-256 · ' + record.sha256.slice(0, 16)),
        s.sim ? '' : tag('ELF · ' + live?.elf.slice(0, 16)),
      ),
    ),
    actions,
  )
}
