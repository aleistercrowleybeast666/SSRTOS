import { tr } from './locale'
import { Json, request } from './api'
import { measurements } from './measurements'
import { checkDetails, checkSummary, reviewStatus, scopeResults } from './checks'
import {
  bytes,
  hex,
  hues,
  info,
  model,
  update,
  profile,
  protectedMode,
  ratio,
  state as s,
} from './state'
import {
  action,
  blank,
  btn,
  esc,
  field,
  grid,
  heading,
  input,
  note,
  panel,
  row,
  stack,
  stat,
  table,
  tag,
  toggle,
  tools,
} from './widgets'
import { icon } from './icons'
import { dispatchPanel } from './schedule'
import { publication } from './inspection'

const run = (name: string) => () => s.command(name)
const runButton = (label: string, command: string, iconName: string, primary = false) =>
  btn(label, run(command), { icon: iconName, kind: primary ? 'primary' : '', id: command })
export function compiler() {
  const cfg = model().system.build,
    p = protectedMode()
  const c = profile()
  const sys = model().system
  const selftest = sys.self_test
  const needsBoard =
    c.proxy_excludes_devices && model().hardware.devices.some((d) => d.settings.init === 1)
  const xtensa = c.driver === 'esp32s3'
  const esp = xtensa || c.driver === 'esp32c3'
  const toolList = esp
    ? [
        [xtensa ? 'xtensa_rustc' : 'rustc', xtensa ? 'Xtensa Rust' : 'Rust'],
        [xtensa ? 'xtensa_gcc' : 'riscv_gcc', xtensa ? 'Xtensa GCC' : 'RISC-V GCC'],
        [xtensa ? 'qemu_s3' : 'qemu_c3', 'Espressif QEMU'],
        ['esptool', 'esptool'],
        ['python', 'Python'],
      ]
    : c.simulation_only
      ? [
          ['rustc', 'Rust'],
          ['cargo', 'Cargo'],
          ['qemu_rv32', 'QEMU RV32'],
        ]
      : [
          ['rustc', 'Rust'],
          ['cargo', 'Cargo'],
          ['arm', 'ARM GCC'],
          ['ld', tr('链接器')],
          ['qemu', 'QEMU'],
          ['gdb', 'GDB'],
          ['openocd', 'OpenOCD'],
          ['lean', 'Lean'],
          ['python', 'Python'],
        ]
  return stack(
    panel(
      tr('构建工作区'),
      stack(
        `<div class="build-steps">${[tr('解析配置'), tr('资源校验'), tr('生成'), tr('编译'), tr('链接'), tr('映像核对'), tr('报告')].map((item) => `<span>${item}</span>`).join(icon('next', 14))}</div>`,
        row(
          runButton(tr('生成'), 'generate', 'file'),
          profile().simulation_only ? '' : runButton(tr('构建固件'), 'build', 'build', true),
          needsBoard ? '' : runButton(tr('QEMU 测试'), 'test', 'run', !!profile().simulation_only),
          runButton(tr('清理输出'), 'clean', 'trash'),
        ),
        needsBoard
          ? note(tr('已启用片内外设。此芯片的 QEMU 模型只支持 CPU 测试，请构建固件并在实板上验证。'))
          : '',
        s.report
          ? row(
              tag(s.report.simulation ? tr('仿真镜像') : tr('目标镜像')),
              checkSummary(s.verified ?? s.report),
              btn(tr('逐项查看'), () => s.navigate('verify'), {
                icon: 'next',
                kind: 'quiet small',
              }),
              tag(
                bytes(s.report.image.flash.programmed_bytes) +
                  (esp
                    ? ' ROM BIN'
                    : c.simulation_only || c.cpu_reference
                      ? ' ' + tr('代码')
                      : ' Flash'),
              ),
              tag(bytes(s.report.image.ram.loaded_or_reserved) + ' RAM'),
            )
          : s.checkError
            ? checkDetails(s.checkError)
            : '',
      ),
      tools(tag(model().system.mode), c.experimental ? tag(tr('实验目标'), 'amber') : ''),
    ),
    `<div class="split equal">${panel(
      tr('编译选项'),
      stack(
        field(tr('优化等级'), cfg, 'opt', { choices: ['0', '1', '2', '3', 's', 'z'], disabled: p }),
        toggle(tr('链接时优化'), cfg, 'lto', tr('跨单元优化受分区与恢复要求限制。'), {
          disabled: p,
        }),
        toggle('Lean 4', cfg, 'lean', tr('检查抽象模型与本次配置的数值命题。'), {
          disabled: p || (c.experimental && !cfg.lean),
        }),
        toggle(tr('影响分析'), cfg, 'impact', tr('关联实际编译依赖和应用契约。'), { disabled: p }),
      ),
    )}${panel(
      tr('工具链'),
      s.doctor
        ? `<dl class="facts compact">${toolList.map(([k, n]) => `<dt>${n}</dt><dd class="tool-version" title="${esc(s.doctor![k])}">${esc(s.doctor![k] || tr('未发现'))}</dd>`).join('')}</dl>`
        : blank(tr('点击检测，检查本机编译、验证和调试工具。')),
      runButton(tr('检测'), 'doctor', 'pulse'),
    )}</div>`,
    !c.experimental || selftest
      ? panel(
          tr('ARM 仿真验收'),
          stack(
            selftest
              ? grid(
                  field(tr('预期处理器异常数'), selftest, 'expected_faults', { min: 0, max: 32 }),
                  note(
                    tr('应用自检必须返回 0，实测异常次数必须匹配。非零次数要求启用 MPU 和故障恢复。'),
                  ),
                )
              : note(
                  tr(
                    '默认检查启动、线程入口和三个节拍。固件调用 ss_arch_simulation_end 或 ss::finish_test 时，请启用应用自检。',
                  ),
                ),
            s.report?.simulation && s.report.simulation_log
              ? `<details><summary>${tr('最近一次仿真记录')}</summary><pre>${esc(s.report.simulation_log)}</pre></details>`
              : '',
          ),
          btn(
            selftest ? tr('改用启动检查') : tr('启用应用自检'),
            () =>
              update(() => {
                if (selftest) delete sys.self_test
                else sys.self_test = { expected_faults: 0 }
              }),
            { id: 'self-test' },
          ),
        )
      : '',
    panel(
      tr('操作日志'),
      `<pre class="terminal" id="console">${esc(s.logs.join('\n') || tr('等待构建命令…'))}</pre>`,
      btn(
        tr('清空'),
        () => {
          s.logs = []
          s.render()
        },
        { kind: 'quiet small' },
      ),
    ),
    s.last
      ? `<details><summary>${tr('查看上次操作的 JSON')}</summary><pre>${esc(JSON.stringify(s.last, null, 2))}</pre></details>`
      : '',
  )
}
const scopes = (): Record<string, string> => ({
  full: tr('全量复查'),
  dependency_closure: tr('检查依赖范围'),
  global_checks_only: tr('全局检查'),
})
function reportPicker() {
  return tools(
    toggle(tr('仿真结果'), s, 'sim', '', {
      local: true,
      onChange: () => {
        s.report = s.impact = s.verified = s.checkError = null
        setTimeout(run('report'), 0)
      },
    }),
    runButton(tr('读取报告'), 'report', 'reset'),
  )
}
function timingResult(status: string) {
  if (status === 'conditional') return tag(tr('假设下成立'), 'green')
  if (status === 'insufficient') return tag(tr('不足或超限'), 'amber')
  return tag(tr('尚未证明'), 'amber')
}
function realtimePanel(firmware?: Json) {
  const rt = s.realtime
  const latency = s.realtimeFailed ? undefined : (rt?.latency ?? firmware?.latency)
  const rows: Json[] = rt?.matrix?.targets ?? []
  return panel(
    tr('实时性验证'),
    stack(
      row(
        runButton(tr('验证工程'), 'realtime', 'time', true),
        runButton(tr('复核工程'), 'realtime-check', 'shield'),
        runButton(tr('验证多架构'), 'realtime-matrix', 'bar'),
        runButton(tr('复核多架构'), 'realtime-matrix-check', 'shield'),
      ),
      note(
        tr(
          'Lean 按磁盘配置验证窗口供给和停止延迟。复核会重新运行证明并比较归档。多架构使用独立的参考假设，不能确认真实芯片的 WCET。',
        ),
      ),
      measurements(),
      rt
        ? stack(
            row(
              tag(rt.mcu),
              tag(rt.theorems + ' ' + tr('条定理')),
              tag(rt.matrix ? tr('含参考架构') : tr('当前工程')),
            ),
            scopeResults([
              [tr('实现对应'), rt.implementation_status],
              [tr('硬件时间'), rt.hardware_time_status],
            ]),
            table(
              [tr('模型'), tr('结果'), tr('已检查的条件')],
              [
                [
                  tr('线程时限'),
                  timingResult(rt.deadline_status),
                  esc(
                    rt.deadline_certificates +
                      ' / ' +
                      rt.timing.rows.length +
                      ' ' +
                      tr('条时限，') +
                      rt.minimum_certificates +
                      ' ' +
                      tr('条最小供给，') +
                      rt.gross_shortfall_witnesses +
                      ' ' +
                      tr('个供给不足见证'),
                  ),
                ],
                [
                  tr('停止延迟'),
                  timingResult(latency.status),
                  esc(
                    latency.declared
                      ? tr('每 tick') +
                          ' ' +
                          latency.cycles_per_tick +
                          ' ' +
                          tr('周期，最低') +
                          ' ' +
                          latency.declared.min_cpu_hz +
                          ' Hz'
                      : latency.reason || tr('未声明 kernel.latency'),
                  ),
                ],
              ],
            ),
            ...(rt.timing.rows as Json[])
              .filter((t) => t.status !== 'conditional')
              .map((t) =>
                note(
                  t.app +
                    ' / ' +
                    t.entry +
                    ' · ' +
                    (t.missing_or_unsupported.join('、') || tr('需求超过已知供给')),
                  'warn',
                ),
              ),
          )
        : latency
          ? row(tag(tr('当前固件报告')), tag(tr('停止延迟')), timingResult(latency.status))
          : s.realtimeFailed
            ? note(tr('实时性检查失败，已隐藏停止延迟结果。请修复问题后重新检查。'), 'warn')
            : blank(tr('验证可独立运行，无需先构建固件。')),
      latency?.declared
        ? stack(
            `<div class="overview-stats three" data-id="stop-summary">${stat(tr('采样误差上界'), latency.sampling_cycles + ' ' + tr('周期'))}${stat(tr('节拍响应上界'), latency.edge_response_cycles + ' ' + tr('周期'), latency.strictly_before_next_edge ? tr('严格早于下一节拍') : tr('响应可能跨节拍'))}${stat(tr('条件停止延迟上界'), latency.stop_ns_decimal + ' ns', tr('限值') + ' ' + latency.declared.stop_limit_ns + ' ns')}</div>`,
            latency.status === 'insufficient'
              ? note(tr('当前假设不能保证按时停止。请复查费用、节拍和限值。'), 'warn')
              : '',
            latency.epoch_bounds?.length
              ? table(
                  [tr('预算 / tick'), tr('最多执行段数'), tr('执行周期上界'), tr('时间上界 / ns')],
                  latency.epoch_bounds.map((v: Json) => [
                    esc(v.budget_ticks),
                    esc(v.max_intervals),
                    esc(v.cycles_decimal),
                    esc(v.ns_decimal),
                  ]),
                )
              : '',
            `<details><summary>${tr('声明假设与计时器')}</summary><pre>${esc(JSON.stringify(latency, null, 2))}</pre></details>`,
          )
        : '',
      rows.length
        ? stack(
            heading(
              tr('参考架构 ·') + ' ' + rows.length + ' ' + tr('项'),
              tr('以下为条件模型。每行独立使用该架构的时钟、费用和中断假设。'),
            ),
            `<div data-id="architecture-table">${table(
              ['CPU', tr('计时器'), tr('响应不动点 / 周期'), tr('停止上界 / ns'), tr('模型')],
              rows.map((t) => [
                esc(t.cpu),
                esc(t.architecture.timer),
                esc(t.interference.least_fixed_point_cycles),
                esc(t.interference.stop_ns),
                timingResult(t.status),
              ]),
            )}</div>`,
          )
        : '',
      rt
        ? `<details><summary>${tr('完整实时性证据')}</summary><pre>${esc(JSON.stringify(rt, null, 2))}</pre></details>`
        : '',
    ),
    tag('Lean 4'),
  )
}

export function verification() {
  const r = s.report,
    lean = r?.lean,
    v = s.verified
  const impact = s.impact ?? r?.impact
  const list = (items: string[]) => (items?.length ? items.map((v) => tag(v)).join(' ') : '—')
  const hash = (r?.image.bin_sha256 ?? '') as string
  return stack(
    panel(
      tr('证据核对'),
      stack(
        row(
          runButton(tr('复核本次构建'), 'verify', 'shield', true),
          runButton(tr('分析变更'), 'impact', 'wire'),
        ),
        v && reviewStatus(v) === 'PASS'
          ? note(
              `${v.image} ${tr('· 已复核')} ${v.files_checked} ${tr('个文件。')}${v.lean_theorems ? tr('Lean 已重新运行。') : ''}`,
              'good',
            )
          : s.checkError
            ? note(tr('最近一次操作未完成，已隐藏之前的构建结果。'), 'warn')
            : note(tr('复核会检查源文件、工具版本、编译记录及 ELF、BIN 和 HEX。需要已有构建结果。')),
        r
          ? row(
              tag(r.mode),
              tag(r.mcu),
              tag(r.simulation ? tr('仿真镜像') : tr('目标镜像')),
              tag(v ? 'ss verify' : 'ss report'),
            )
          : '',
        v || r || s.checkError ? checkDetails(v ?? r ?? s.checkError!) : '',
        hash ? `<div class="digest"><small>BIN SHA-256</small><code>${esc(hash)}</code></div>` : '',
      ),
      reportPicker(),
    ),
    dispatchPanel(r),
    realtimePanel(lean),
    lean?.ready_queue
      ? panel(
          tr('调度器每次选择的上界'),
          stack(
            table(
              [tr('预留线程槽'), tr('非空队列访问'), tr('线程检查'), tr('条件定理')],
              [
                [
                  esc(lean.ready_queue.thread_slots),
                  esc(lean.ready_queue.priority_visits_at_most),
                  esc(lean.ready_queue.thread_tests_at_most),
                  esc(lean.ready_queue.theorem),
                ],
              ],
            ),
            note(
              tr(
                '要求轮转后就绪队列无重复，位图一致，资格掩码正确。此处统计操作次数。换算时间还需固定开销、访存等待及各步的周期上界。',
              ),
            ),
          ),
        )
      : '',
    lean?.mpu_stacks?.length
      ? panel(
          tr('异常现场与用户栈'),
          stack(
            table(
              [
                tr('应用 / 线程'),
                tr('栈下界'),
                tr('栈上界'),
                tr('保护区'),
                tr('最大现场'),
                tr('用户栈上限'),
              ],
              lean.mpu_stacks.map((v: Json) => {
                const app = r?.image?.applications?.[v.app]
                return [
                  esc(`${app?.name ?? v.app} / ${app?.threads?.[v.thread]?.name ?? v.thread}`),
                  hex(v.low),
                  hex(v.high),
                  bytes(v.guard_bytes),
                  bytes(v.max_context_bytes),
                  bytes(v.max_user_bytes),
                ]
              }),
            ),
            note(
              tr(
                '已扣除保护区和含对齐填充的最大异常现场。用户栈上限是可供应用使用的空间。实际峰值、递归深度和异常处理栈仍需核验。',
              ),
            ),
          ),
        )
      : '',
    impact
      ? panel(
          tr('增量影响'),
          stack(
            row(
              tag(scopes()[impact.review] ?? impact.review, 'amber'),
              tag(impact.baseline_intact ? tr('基线完整') : tr('无可靠基线')),
            ),
            table(
              [tr('复查依据'), tr('应用或文件')],
              [
                [tr('直接变动'), list(impact.direct)],
                [tr('复查范围'), list(impact.affected)],
                [tr('映像已变'), list(impact.changed_component_images)],
                [tr('映像稳定'), list(impact.unchanged_component_images)],
                [tr('未检测到依赖'), list(impact.outside_detected_scope)],
                [tr('输入变化'), list(impact.changed_project_inputs)],
                [tr('全局检查原因'), list(impact.global_reasons)],
              ],
            ),
            (impact.graph?.length ?? 0) > 0
              ? table(
                  [tr('源'), tr('依赖方'), tr('关系')],
                  impact.graph.map((edge: string[]) => edge.map(esc)),
                )
              : '',
            note(tr('即使映像未变，也需重新检查共享资源和集成环境。不会自动复用历史安全结论。')),
          ),
        )
      : '',
    lean
      ? panel(
          tr('Lean 证明范围'),
          stack(
            scopeResults([
              [tr('实现对应'), lean.implementation_refinement_status],
              [tr('机器码语义'), lean.binary_semantics_status],
              [tr('硬件时间'), lean.hardware_time_status],
              [tr('实际栈峰值'), lean.user_stack_usage_status],
              [tr('整机可调度性'), lean.schedulability_status],
            ]),
            table(
              [tr('配置约束'), tr('命题数量')],
              Object.entries(lean.facts).map(([name, n]) => [esc(name), esc(n)]),
            ),
            ...lean.unresolved_timing.map((item: string) => note(item, 'warn')),
            `<details><summary>${tr('传递公理与声明假设')}</summary><pre>${esc(JSON.stringify({ assumptions: lean.assumptions, axioms: lean.transitive_axioms }, null, 2))}</pre></details>`,
          ),
        )
      : '',
    note(tr('Lean 结果只覆盖列出的模型命题与假设。应用和板级时序需单独验证。')),
  )
}
function meter(name: string, n: number, total: number, color: string) {
  return `<div class="meter">${heading(name, bytes(n) + ' / ' + bytes(total), tag(ratio(n, total).toFixed(1) + '%'))}<div><i style="width:${ratio(n, total)}%;background:${color}"></i></div></div>`
}
function memoryLayout(f: Json, r: Json) {
  if (f.elf_load_bytes == null) return ''
  const count = (n: number) => esc(String(n))
  return `<details data-id="memory-layout"><summary>${tr('查看 Flash 和 RAM 字节明细')}</summary>${stack(
    table(
      [tr('Flash 格式'), tr('字节数'), tr('新增字节')],
      [
        [tr('HEX 有效数据'), count(f.programmed_bytes), '—'],
        [
          tr('ELF 装载段'),
          count(f.elf_load_bytes),
          `+${count(f.segment_padding_bytes)} · ${tr('段内填充')}`,
        ],
        [tr('BIN 文件'), count(f.raw_bin_bytes), `+${count(f.bin_gap_bytes)} · ${tr('段间空洞')}`],
      ],
    ),
    table(
      [tr('RAM 构成'), tr('字节数')],
      [
        [tr('内核和未分区数据'), count(r.kernel_and_unpartitioned_segments)],
        [tr('异常栈'), count(r.msp)],
        [tr('应用分区'), count(r.application_partitions)],
        [tr('已分配或保留 RAM'), count(r.loaded_or_reserved)],
      ],
    ),
    note(tr('Flash 按文件布局统计。线程栈已计入 RAM 各项，分区间的对齐空隙另计。')),
  )}</details>`
}
export function analysis() {
  const image = s.report?.image,
    t = s.report?.timing ?? s.preview?.timing
  const f = image?.flash,
    r = image?.ram
  const status: Record<string, string> = {
    conditional: tr('条件成立'),
    unknown: tr('条件不足'),
    insufficient: tr('供给不足'),
  }
  return stack(
    panel(
      tr('静态资源'),
      image
        ? stack(
            grid(
              meter(
                f.rom_boot_image
                  ? tr('ROM 镜像')
                  : f.simulated_code_memory
                    ? tr('仿真代码')
                    : tr('HEX 有效数据'),
                f.programmed_bytes,
                f.capacity,
                hues[0],
              ),
              meter(tr('已分配或保留 RAM'), r.loaded_or_reserved, r.capacity, hues[1]),
            ),
            `<div class="overview-stats">${stat(f.rom_boot_image ? tr('BIN 含文件头') : tr('BIN 含空洞'), bytes(f.raw_bin_bytes))}${stat(tr('异常栈'), bytes(r.msp))}${stat(tr('线程栈'), bytes(r.thread_stacks))}${stat(tr('实测 RAM 峰值'), bytes(r.measured_peak))}</div>`,
            memoryLayout(f, r),
            r.compact_stack_requested
              ? note(
                  r.compact_stack_active
                    ? tr('精简异常栈已生效。栈底标记只能帮助发现部分溢出。')
                    : tr('当前配置使用常规异常栈，精简预留未生效。'),
                )
              : '',
            table(
              [
                tr('应用'),
                tr('Flash 映像'),
                tr('私有数据'),
                tr('静态栈预留'),
                tr('动态栈'),
                tr('堆'),
                tr('RAM 起点'),
              ],
              image.applications.map((a: Json) => [
                esc(a.name),
                a.flash_image_bytes == null ? tr('未拆分') : bytes(a.flash_image_bytes),
                a.private_data_bss == null ? tr('未拆分') : bytes(a.private_data_bss),
                bytes(a.stack_reservation),
                bytes(a.dynamic_stacks),
                bytes(a.heap),
                a.partition ? hex(a.partition.ram) : '—',
              ]),
            ),
            image.applications.some(
              (a: Json) =>
                a.ipc_byte_payload ||
                a.ipc_queue_payload ||
                a.ipc_pool_payload ||
                a.ipc_wait_sources ||
                a.ipc_event_links,
            )
              ? table(
                  [
                    tr('应用'),
                    tr('队列数据'),
                    tr('字节流与消息'),
                    tr('私有块池'),
                    tr('块池起点'),
                    tr('等待集成员总数'),
                    tr('事件链数'),
                    tr('最长路径'),
                  ],
                  image.applications.map((a: Json) => [
                    esc(a.name),
                    bytes(a.ipc_queue_payload),
                    bytes(a.ipc_byte_payload),
                    bytes(a.ipc_pool_payload),
                    a.ipc_pool_base == null ? '—' : hex(a.ipc_pool_base),
                    esc(a.ipc_wait_sources),
                    esc(a.ipc_event_links ?? 0),
                    esc(a.ipc_event_depth ?? 0),
                  ]),
                )
              : '',
          )
        : blank(tr('构建后读取报告，可查看实际固件和预留资源。')),
      reportPicker(),
    ),
    f?.rom_boot_image
      ? panel(
          tr('双段装载'),
          stack(
            grid(
              meter(tr('IRAM · 指令'), r.iram_loaded, r.iram_capacity, hues[0]),
              meter(
                tr('DRAM · 数据与栈'),
                r.loaded_or_reserved - r.iram_loaded,
                r.dram_capacity,
                hues[1],
              ),
            ),
            row(
              tag('IRAM ' + hex(r.iram_base)),
              tag('DRAM ' + hex(r.base)),
              tag(tr('入口') + ' ' + hex(image.entry)),
            ),
            note(tr('ELF 和 HEX 使用 RAM 地址。ROM 文件包含两段装载记录和校验信息，未验证实体板。')),
          ),
          tag(image.xtensa_windowed_abi ? 'Xtensa LX7' : 'RV32IMC'),
        )
      : '',
    image?.cores > 1
      ? panel(
          tr('静态分核'),
          stack(
            grid(
              ...Array.from({ length: image.cores }, (_, cpu) =>
                stack(
                  heading('CPU ' + cpu, '', tag(tr('固定'))),
                  table(
                    [tr('应用'), tr('线程'), tr('栈起点'), tr('预留')],
                    image.applications
                      .filter((a: Json) => a.cpu === cpu)
                      .flatMap((a: Json) =>
                        a.threads.map((t: Json) => [
                          esc(a.name),
                          esc(t.name),
                          hex(t.base),
                          bytes(t.bytes),
                        ]),
                      ),
                  ),
                ),
              ),
            ),
            note(
              image.xtensa_windowed_abi
                ? tr('独立 TIMG0 / TIMG1 和 CPU 中断。共享总线、DMA 和中断延迟上界未知。')
                : tr('QEMU virt 使用 CLINT 和共享 RAM。未验证实际多核器件。'),
            ),
          ),
        )
      : '',
    image?.cpu === 'cortex-m7'
      ? panel(
          tr('M7 地址映射'),
          stack(
            row(
              tag(tr('代码') + ' ' + hex(f.base)),
              tag('RAM ' + hex(r.base)),
              tag(image.simulation ? tr('CPU 代理') : tr('目标固件')),
            ),
            image.sdram
              ? note(tr('SDRAM 规划') + ' ' + bytes(image.sdram.bytes) + tr('，链接 0 B，未启动'))
              : '',
            image.dma_staging
              ? note(
                  tr('DMA 暂存区') +
                    ' ' +
                    hex(image.dma_staging.address) +
                    tr('，独占') +
                    ' ' +
                    bytes(image.dma_staging.bytes),
                )
              : '',
            image.simulation
              ? note(tr('仿真布局仅供 CPU 检查。未启用缓存，不可烧录。'), 'warn')
              : note(
                  tr('指令缓存') +
                    (image.cache.instruction_requested ? tr('已配置') : tr('关闭')) +
                    tr('，数据缓存') +
                    (image.cache.data_requested ? tr('已配置') : tr('关闭')) +
                    tr('。实板状态待验证。'),
                ),
          ),
        )
      : '',
    image
      ? panel(
          tr('运行时布局'),
          `<div class="layout-bars">${Object.entries(r.compiler_layout as Record<string, number>)
            .filter(([, n]) => n > 0)
            .map(
              ([key, n]) =>
                `<div><span>${esc(key)}</span><i><b style="width:${ratio(n, Math.max(r.compiler_layout.runtime, n))}%"></b></i><strong>${bytes(n)}</strong></div>`,
            )
            .join('')}</div>`,
          '',
          tr('以下为固件中的结构体或字段尺寸。存在父子关系，不可直接相加。'),
        )
      : '',
    image
      ? panel(
          tr('线程栈'),
          table(
            [tr('应用'), tr('线程'), tr('静态预留'), tr('实测峰值')],
            image.applications.flatMap((a: Json) =>
              a.threads.map((th: Json) => [esc(a.name), esc(th.name), bytes(th.bytes), bytes(th.peak)]),
            ),
          ),
        )
      : '',
    t
      ? panel(
          tr('时间供给'),
          stack(
            table(
              [
                tr('应用 / 线程'),
                tr('周期'),
                tr('截止'),
                tr('需求'),
                tr('毛供给'),
                tr('净供给'),
                tr('筛查'),
              ],
              t.rows.map((v: Json) => [
                esc(v.app) + ' / ' + esc(v.entry),
                esc(v.period_ticks),
                esc(v.deadline_ticks),
                esc(v.known_demand_ticks),
                esc(v.gross_supply_ticks),
                esc(v.net_supply_if_stated_bounds_hold),
                tag(status[v.status] || v.status, v.status === 'conditional' ? 'green' : 'amber'),
              ]),
            ),
            ...t.rows
              .filter((v: Json) => v.missing_or_unsupported.length)
              .map(
                (v: Json) =>
                  `<details><summary>${esc(v.entry)} ${tr('· 缺失的假设')}</summary><p>${esc(v.missing_or_unsupported.join(' · '))}</p></details>`,
              ),
            scopeResults([
              [tr('硬件时间'), t.hardware_bounds_status],
              [tr('整机可调度性'), t.schedulability_status],
            ]),
            note(tr('仅按声明的时间假设检查供给。实际 WCET 和整机截止时间由项目集成方核验。')),
          ),
          tag(tr('单位 · tick')),
        )
      : '',
    runButton(tr('构建并刷新'), 'build', 'build', true),
  )
}
async function bench(action: string, execute: boolean) {
  const b = s.bench,
    hw = model().hardware
  if (s.dirty) {
    info(tr('硬件操作前请保存并重新构建。'))
    return
  }
  if (action !== 'monitor' && b.probe && !/^[A-Za-z0-9_-]{3,64}$/.test(b.probe)) {
    info(tr('探针序列号需为 3–64 个字母、数字、下划线或连字符。'))
    return
  }
  if (execute) {
    if (b.confirm !== hw.mcu + '@' + hw.board) {
      info(tr('请输入完整的 MCU@板名。'))
      return
    }
    if (action === 'monitor' ? !b.port : !b.probe) {
      info(tr('请指定目标串口或探针序列号。'))
      return
    }
    const operation: Record<string, string> = {
      flash: tr('将写入 Flash、验证并复位。'),
      debug: tr('将复位并暂停目标，启动本地 GDB 服务。'),
      monitor: tr('将连接串口。发送内容为') + ' ' + (b.send || tr('空，仅接收')),
      identify: tr('将读取 CPUID、器件 ID 和 Flash 容量，不复位。'),
      observe: b.halt ? tr('将短暂停核读取测试状态并恢复。') : tr('将在线读取测试状态，不停核。'),
      cycles: tr('将短暂停核读取内核采样记录，随后恢复。'),
      inspect: tr('将在线核对程序并读取上次发布的快照，不停核。'),
    }
    const target = action === 'monitor' ? b.port : b.adapter + ' · ' + b.probe
    if (
      !(await s.confirm(
        tr('执行实机操作？'),
        `${action} · ${b.confirm}\n${target}\n${operation[action]}`,
        tr('继续'),
      ))
    )
      return
  }
  await s.command('bench', { action, execute, data: b })
}
export function debug() {
  if (profile().experimental || profile().cpu_reference) {
    const sim = s.report?.simulation ? s.report.simulation_log : null
    return panel(
      tr('仿真诊断'),
      stack(
        note(
          profile().cpu_reference
            ? tr('仅支持 CPU 参考仿真 ·') + ' ' + profile().simulation_scope
            : profile().simulation_only
              ? tr('仅支持双核 virt 仿真。没有关联实体开发板。')
              : tr('仿真分别检查 ELF 入口和 ROM 从临时 Flash 启动。当前机型未开放实板烧录或串口连接。'),
        ),
        row(
          runButton(tr('QEMU 测试'), 'test', 'run', true),
          btn(tr('资源报告'), () => s.navigate('analysis'), { icon: 'next' }),
        ),
        sim ? `<pre id="simulation-log">${esc(sim)}</pre>` : blank(tr('运行仿真后在这里查看结果。')),
      ),
      tag(model().hardware.mcu),
    )
  }
  const b = s.bench,
    hw = model().hardware
  const identity = hw.mcu + '@' + hw.board
  if (b.target !== identity) {
    s.observation = null
    Object.assign(b, { target: identity, confirm: '', probe: '', port: '', send: '', halt: false })
    s.terminal = ''
  }
  const supported = ['f407', 'g474', 'h743'].includes(profile().driver)
  if (!supported && b.adapter !== 'stlink') {
    b.adapter = 'stlink'
    b.probe = b.confirm = ''
    b.halt = false
  }
  const dap = b.adapter === 'cmsis-dap'
  const k = model().system.kernel
  const trace = !!k.schedule_trace || !!k.cycle_trace || !!k.job_trace
  const fixture =
    /^bench_(boot|core|adc|oled|qspi|fdcan|dma|uart|bxcan|realtime|frames|blocks|events|memory|device|recovery|timing)$/.test(
      model().system.name,
    )
  const allowHalt = model().system.name !== 'bench_dma'
  if (!allowHalt || !dap) b.halt = false
  return stack(
    panel(
      tr('台架连接'),
      stack(
        grid(
          field(tr('调试器'), b, 'adapter', {
            local: true,
            render: true,
            choices: supported ? ['stlink', 'cmsis-dap'] : ['stlink'],
            onChange: () => {
              s.observation = null
              b.probe = b.confirm = ''
              b.halt = false
              s.terminal = ''
            },
          }),
          field(tr('探针序列号'), b, 'probe', {
            local: true,
            placeholder: dap ? 'DAPLink · USB Bulk' : 'ST-Link',
            render: true,
            onChange: () => {
              s.observation = null
              b.confirm = ''
            },
          }),
          field(tr('板卡确认'), b, 'confirm', { placeholder: identity, local: true }),
        ),
        note(
          tr('目标为') +
            ' ' +
            identity +
            '。' +
            (dap ? tr('使用 CMSIS-DAP v2（DAPLink USB Bulk）。') : tr('使用 ST-Link。')) +
            tr('请核对芯片、容量、电源、时钟和 SWD 接线。预演不访问硬件。'),
          'warn',
        ),
        row(
          btn(tr('烧录预演'), () => bench('flash', false)),
          btn(tr('调试预演'), () => bench('debug', false)),
          btn(tr('实际烧录…'), () => bench('flash', true), { kind: 'danger' }),
          btn(tr('启动调试…'), () => bench('debug', true), { icon: 'debug' }),
        ),
        dap
          ? row(
              btn(tr('识别预演'), () => bench('identify', false), { id: 'identify-plan' }),
              btn(tr('读取芯片信息…'), () => bench('identify', true), { id: 'identify-live' }),
            )
          : '',
        dap && model().system.services.debug_snapshot
          ? row(
              btn(tr('快照预演'), () => bench('inspect', false), { id: 'inspect-plan' }),
              btn(tr('在线读取快照…'), () => bench('inspect', true), {
                id: 'inspect-live',
                kind: 'soft',
              }),
              tag(tr('SSD1 · 不停核')),
            )
          : '',
        dap && fixture
          ? stack(
              row(
                field(tr('两次读取间隔'), b, 'seconds', { unit: tr('秒'), local: true }),
                toggle(
                  tr('短暂停核'),
                  b,
                  'halt',
                  allowHalt ? tr('默认在线读取，停核会影响时序。') : tr('DMA 测试只允许在线读取。'),
                  { local: true, disabled: !allowHalt },
                ),
              ),
              row(
                btn(tr('状态预演'), () => bench('observe', false), { id: 'observe-plan' }),
                btn(tr('读取台架状态…'), () => bench('observe', true), { id: 'observe-live' }),
              ),
            )
          : '',
        trace && (dap || (!!k.cycle_trace && profile().driver === 'f407'))
          ? row(
              btn(tr('采集预演'), () => bench('cycles', false), { id: 'cycles-plan' }),
              btn(tr('暂停并采集…'), () => bench('cycles', true), { id: 'cycles-live' }),
              tag(
                k.schedule_trace
                  ? tr('SSP1 · 逐节拍')
                  : k.job_trace
                    ? tr('SSJ1 · 周期任务')
                    : 'SSC1 · DWT',
              ),
            )
          : trace
            ? note(tr('切换到 cmsis-dap 后可采集此固件的内核记录。'))
            : '',
      ),
      tag('OpenOCD · GDB'),
    ),
    model().system.services.debug_snapshot ? publication(reportPicker()) : '',
    panel(
      tr('串口与 Shell'),
      stack(
        grid(
          field(tr('端口'), b, 'port', { local: true, placeholder: 'COM3' }),
          field(tr('波特率'), b, 'baud', { local: true }),
          field(tr('接收时长'), b, 'seconds', { unit: tr('秒'), local: true }),
        ),
        tools(
          ...['sys info', 'thread list', 'thread stack', 'thread budget', 'fault list'].map((cmd) =>
            btn(
              cmd,
              () => {
                b.send = cmd
                s.render()
              },
              { kind: 'small mono' },
            ),
          ),
        ),
        row(
          input(b, 'send', { local: true, placeholder: tr('留空只接收。点击上方命令填入内容') }),
          btn(tr('预演'), () => bench('monitor', false)),
          btn(tr('连接串口…'), () => bench('monitor', true), { kind: 'soft' }),
        ),
        `<pre class="terminal" id="console">${esc(s.terminal || tr('未连接串口或探针。'))}</pre>`,
      ),
      btn(
        tr('清空'),
        () => {
          s.terminal = ''
          s.render()
        },
        { kind: 'quiet small' },
      ),
    ),
  )
}
