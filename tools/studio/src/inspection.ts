import { Json } from './api'
import { hex, state as s } from './state'
import { blank, esc, grid, heading, note, panel, row, stack, stat, table, tag } from './widgets'

const labels: Record<string, string> = {
  Ready: '就绪',
  Waiting: '等待',
  Dormant: '休眠',
  Suspended: '挂起',
  Running: '运行',
  Starting: '启动中',
  Stopped: '停止',
  Stopping: '停止中',
  Paused: '暂停',
  Faulted: '故障',
}
const kind: Record<number, string> = {
  0: '现场检查失败',
  3: '硬故障',
  4: '内存保护',
  5: '总线错误',
  6: '用法错误',
  128: '线程预算耗尽',
  129: '应用预算耗尽',
  130: '栈帧异常',
}
const budget = (o: Json) => (o.remaining == null ? '—' : esc(o.remaining) + ' / ' + esc(o.limit))
const code = (v: number) => esc(hex(v))
export function publication(picker: string) {
  const live = s.observation
  const record = s.sim ? s.report?.inspection : live?.inspection
  const actions = row(tag('SSD1 · 只读'), picker)
  const name = '线程与故障'
  if (!record?.available)
    return panel(
      name,
      blank(
        s.dirty
          ? '保存并重新构建后才能读取对应快照。'
          : s.sim
            ? record
              ? '仿真结束时控制台尚未发布快照。'
              : '运行 QEMU 或读取已有仿真报告。'
            : '在台架连接中选择 cmsis-dap 并读取快照，或切换到仿真结果。',
      ),
      actions,
    )
  const faults = record.faults as Json[]
  const threads = record.threads as Json[]
  const applications = record.apps as Json[]
  const origin = s.sim ? 'QEMU · 仿真停止时' : '实板读取 · ' + live?.observed_utc
  return panel(
    name,
    stack(
      row(
        tag(origin, s.sim ? '' : 'green'),
        tag('发布序号 ' + record.generation),
        tag('时基 ' + record.tick_hz + ' Hz'),
      ),
      grid(
        stat('累计节拍', record.ticks, '空闲 ' + record.idle_ticks + ' 拍'),
        stat('线程', String(threads.length), applications.length + ' 个应用'),
        stat('可见故障', String(faults.length), '最近 8 个槽位', ''),
      ),
      '<div data-id="inspection-threads">' +
        table(
          [
            '线程',
            '应用',
            '发布时状态',
            '优先级',
            '栈深 / 分配 B',
            '调入',
            'CPU 拍',
            '预算余量 / 上限',
            '耗尽',
            '超期',
          ],
          threads.map((t) => [
            esc(t.entry),
            esc(t.app),
            tag(t.current ? '运行中' : (labels[t.state] ?? t.state), t.current ? 'green' : ''),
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
        '状态取自控制台发布的瞬间，可能早于读取时刻。栈深取自保存现场的最大观测值，不保证覆盖栈峰值。预算单位为节拍。',
      ),
      record.saturated ? note('部分 CPU 计数已饱和。', 'warn') : '',
      heading('应用状态'),
      table(
        ['应用', '阶段', '代数', '故障计数', '预算余量 / 上限', '耗尽'],
        applications.map((a) => [
          esc(a.name),
          esc(labels[a.phase] ?? a.phase),
          esc(a.generation),
          esc(a.faults),
          budget(a),
          esc(a.exhaustions ?? '—'),
        ]),
      ),
      heading('故障记录', '仅显示控制台自身及其获准监督的应用。槽位按新到旧排列。'),
      '<div data-id="inspection-faults">' +
        table(
          ['槽位', '节拍', '类别', '应用', '线程', '代数', 'PC', 'SP', '状态', '地址', 'EXC_RETURN'],
          faults.map((f) => [
            esc(f.age),
            esc(f.tick),
            esc(kind[f.kind] ?? f.kind),
            esc(f.app),
            esc(f.entry),
            esc(f.generation),
            code(f.pc),
            code(f.sp),
            code(f.status),
            code(f.address),
            code(f.exception_return),
          ]),
          '没有可见的故障记录。',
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
