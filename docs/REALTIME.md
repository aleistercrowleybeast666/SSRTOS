# 实时性验证

## 从执行需求到停止延迟

- [指令路径](JOB_PATHS.md)根据每块板的应用字节计算两个任务的普通指令与 SVC 次数上界，给出满足声明周期数的条件。
- [周期任务实板采样](JOB_TRACE.md)按完成请求记录 DWT 时间戳，单独保留服务主体与跨节拍信息。
- [时间契约](REALTIME_TARGETS.md)检查给定中断、调度及频率假设下的停止延迟。
- [实板采样](PERFORMANCE_HARDWARE.md)记录另一组基准的周期分布。

## 快速复现

在仓库根目录使用 PowerShell 7。需要固定为工程配置的 Lean 4.19.0，编译器提交在 [protected-v1.toml](../tools/profiles/protected-v1.toml) 中。此项只分析声明和数学模型，不编译应用或连接探针。

```powershell
. .\scripts\env.ps1
cargo build --locked -p ss-cli
ss realtime examples/incremental --strict
ss realtime examples/incremental --check --json
ss realtime examples/protected_timing --json
python tests/host/realtime.py
```

首次执行写入工程的 `.ss/realtime`。Realtime.lean 是待检查的自包含命题，lean.log 保存传递公理报告，report.json 包括输入摘要、工具链、任务行和结论。`--check` 从两份 TOML 和 SDK 模型重建命题，重跑 Lean，并比较报告与日志。`--strict` 要求每个任务都有条件时限证书，缺项或不足时返回 SS427。未加该选项时，进程成功只表示分析及所列证明检查完成。Protected 开发构建和显式启用 Lean 的工程会把相同的窗口和任务命题写入 Evidence.lean。单独完成这一步不能改变发布状态。

| 任务状态 | 可据此判断的范围 |
| --- | --- |
| `conditional` | 给定时间模型、释放假设和声明的所有上界成立时，满足跟踪契约的任务能在给定时限内完成。 |
| `unknown` | 缺少 WCET、阻塞、开销等条件，或使用尚不支持的执行策略。通常仍可验证窗口供应。 |
| `insufficient` | 静态充分条件失败。过于保守的假设同样会造成失败，不能直接推断实机超时。 |

## 在任意相位计算窗口供应

令 F 为主帧 tick 数，D 为相对时限，要求 0 < D ≤ F。对单个应用，把 `system.toml` 的窗口化为有序、互不重叠的半开区间 [a,b)。在长度不超过两帧的前缀上计算累计授权量 P。每个窗口在首帧内贡献 min(t,b) − min(t,a)，再加第二帧已经覆盖的部分。

从相位 p 起的一次任务得到的毛供应量为 P(p+D) − P(p)。证明的关键是把区间向右移动一个 tick。若起点处有供应，移走一个授权 tick，右端最多引入一个，供应不会增加。若起点处没有供应，向左移动穿过同一个空档也不会增加供应。因此检查相位零、帧终点和各窗口右端足以给出全体相位的下界。再用一个实际达到下界的相位证明最小值是精确的。

[分析器](../tools/cli/src/analysis.rs) 独立计算分段线性函数的候选断点。Lean 用原始区间和给出的见证相位检查结果，不需要信任分析器找到最小值的过程。数字到原始区间的转换仍需信任。长于一帧的分析只列算术结果，没有这个全相位证书。

## 从可用时隙到按时完成

[SSRealtime.lean](../proof/SSRealtime.lean) 将一个时隙分为窗口外、当前任务可执行、竞争线程、阻塞、中断、内核开销或空闲。每个时隙只能归入一类。尚有工作且已经获得窗口的任务不能无故空闲。只有当前任务得到执行时，其剩余需求才减一。允许中断或阻塞切碎执行，按整 tick 保守覆盖这些损失。到最后一个授权时隙结束前必须完成任务以及完成调用。

- `rtPrefixStep`、`rtDoubleStep`、`rtTraceSupply` 把区间求和与逐 tick 授权联系起来。
- `rtSlide`、`rtAllPhases`、`rtExactMinimum` 证明所有相位的下界和达到最小值的见证。
- `rtPendingBalance` 通过轨迹归纳证明，如果任务仍没做完，授权量必然已花在执行或四类延迟上。结合限额，`rtDeadline` 排除满足充分条件却仍有工作剩余的轨迹。
- `rtSound` 在给定任务表上重新计算同级与更高优先级的执行需求、全应用需求、周期对齐及预算，并证明在已扣费量与剩余工作满足约束时，两级账户仍有可用余额。
- `rtTraceExists` 构造没有竞争的执行轨迹，使上述条件有实例。`rtShortfallWitness` 在最差相位毛供应小于声明需求时构造未完成的轨迹。这是给定需求下的数学反例。实际任务可能远低于声明的上界。

例如 [主机回归](../tests/host/realtime.py) 的 40 tick 主帧包含 [0,8)、[18,28)、[35,39) 三个窗口。低优先级任务的时限为 32 tick，最少得到 14 tick。它需要 6 tick，自身之外有 3 tick 的高优先级干扰和 1 tick 阻塞。区间最多跨两帧，每帧为 IRQ 和内核各留 1 tick，合计恰好 14。把执行需求改成 7 tick，静态条件就不再满足。把时限缩短到 7 tick 时，存在完全落在闭窗间隔的相位。

## 成立条件和实现边界

当前任务模型限单核、固定周期节拍、静态线程和普通固定优先级。应用和线程预算按同一帧补充。假设每个作业每帧同步释放一次，开始时没有上帧遗留需求，无独立抖动、自挂起或额外激活。抢占阈值等于线程优先级。对同级竞争线程计入一次完整执行量。优先级继承、锁、串行临界区和恢复引入的阻塞必须由给出的上界覆盖。跨帧前缀的中断与内核开销各预留两帧，竞争线程的总工作仍需满足所列的单次发布约束。

`wcet_ticks` 必须足以覆盖程序至完成调用的需求、分段取整和实作中的扣费偏差。在一次补充周期内，已对本线程扣费的 tick 加剩余工作不得超过这个声明，已对其他线程扣费的量不得超过其总声明。工作守恒、实际完成调用顺序、阻塞与中断界限未由源代码自动推导。分段执行可能在多个 tick 边界间避开采样。单纯的 tick 余额不能证明墙钟时间或累计物理 CPU 占用上界。

对应实作见 [时间账户和窗口](../kernel/src/time.rs)、[异常入口](../arch/arm/entry.S) 与 [调度及扣费](../arch/arm/runtime.rs)。禁止把代理仿真、[台架最大样本](PERFORMANCE_HARDWARE.md) 或有界配置的数学命题当作实际芯片 WCET。

针对各内核的优先级编码、线程栈帧、中断开销递推、计数器重装及回绕问题，见[跨架构时间验证](ARCHITECTURE_TIMING.md)。

## 从节拍到物理时间

[SSClock.lean](../proof/SSClock.lean) 单独证明周期、延迟及扣费的算术契约。在[双任务工程](../examples/realtime)里，线程调用 `ss_kernel_job_complete`，并在下次释放时继续执行。配置采用 500 Hz 的周期节拍，不启用 tickless。运行以下命令分别重建配置命题和固件证据。

```powershell
ss realtime examples/realtime --strict --require-latency
ss realtime examples/realtime --strict --require-latency --check --json
ss build examples/realtime
ss verify examples/realtime
ss test examples/realtime
python tests/host/latency.py
python tests/performance/realtime_report.py --check
```

**计数周期。** 设处理器每 tick 的周期数为 P，计时源每 tick 的计数为 N。要求两者在各自频域内均为正整数。`rtTimerSound` 证明任意 k 个 tick 的计数乘积按频率相等。本工程的 SysTick 使用内核时钟，N = P，重装值 P − 1 必须在 1 到 0xffffff 之间。参考 ST [M4 编程手册](https://www.st.com/resource/en/programming_manual/pm0214-stm32-cortexm4-mcus-and-mpus-programming-manual-stmicroelectronics.pdf#page=226)及 [M7 编程手册](https://www.st.com/resource/en/programming_manual/pm0253-stm32f7-series-and-stm32h7-series-cortexm7-processor-programming-manual-stmicroelectronics.pdf#page=214)。取时钟下界是为了覆盖频率偏差，周期数按目标设置确定。变频、暂停计数或完全独立漂移的时钟超出模型。

**单次停止。** 令 L 为表中十项最大成本之和。从一个理想节拍边沿到异常、记账和调度切换结束，所有可能的路径必须被这十项覆盖。要求 L 严格小于 P。`rtBeforeNextEdge` 证明每次响应能在下一边沿前结束。一个需要等到下一采样点才能生效的停止条件，在整数周期模型内最多再等待 P − 1 个周期。设 f 为 CPU 频率下界，则

```text
B = P − 1 + L
T = ceil(B × 1,000,000,000 / f) ns
```

`rtRoundUp` 和 `rtConservativeNs` 证明了向上取整及选取较低频率的保守性。`rtLatencySound` 还检查 T 不大于声明的目标。这里的停止是已经满足停止条件的任务被切出。它不包括外设执行器动作、调度器尚未判断任务应该停止的时间或物理信号检测前的延迟。必须假设没有漏采或丢失节拍，成本按整条路径累加并覆盖所有嵌套和缓存状态。`ss realtime` 不解析应用程序来推导这些成本。

**分段累计。** 在一次补充周期内，将执行划分为若干连续片段 [start, stop)。如果第 k 个理想边沿加上最迟响应时间不晚于 stop，则 k 不得大于 floor(start/P) 加该片段已扣的 tick。这是 `RtAccounted` 的假设。`rtSliceBound` 和 `rtFragmentBound` 证明，若总扣费不超过 Q，片段数不超过 K，累计执行量至多 Q × P + K × B 周期。此处 K 必须包括抢占、让出、等待和窗口关闭造成的重新进入，也要对整个应用的额度成立。`rtSubTickExample` 给出单个片段消耗 P − 1 周期而不扣费的反例。缺乏分段数上界时，不能将 Q 直接换算为物理占用上限。

## 判定与实测

`--strict` 会拒绝未知的任务时限、时限条件不足或已经声明却无法满足的停止条件。`--require-latency` 还要求具备合格的周期停止契约。两者配合使用。未填延迟字段时停止时间保持未知，缺少任务成本时停止界也无法代替时限证明。具备输入而不满足界限时，报告包含一条判据为假的 Lean 命题。脚本用比上界少 1 ns 以及响应成本恰好等于下一周期来验证拒绝分支。

参见[三板配置重放与台架样本对照](REALTIME_TARGETS.md)。硬件观测保留独立镜像和负载。使用者还须验证汇编入口、编译后控制流、临界区、异常屏蔽、总线竞争及外部时钟的对应关系。正式 Protected 发布门禁保持关闭。
