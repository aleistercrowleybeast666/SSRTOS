# 实时性验证

## 从执行需求到停止延迟

**先确认所问的时间。** 同一份工程可以通过制品复核，同时缺少应用 WCET、物理停止延迟上界或持续 CPU 供应下界。`ss realtime` 的结果只覆盖所声明的条件模型。

|问题|可检查的证据|还需要什么|
|---|---|---|
|应用能不能按期完成|`ss realtime` 计算窗口毛供应，按声明扣除干扰与开销，再检查周期任务的需求|业务路径的 WCET、阻塞、到达和恢复上界。集成方负责提供并复核这些输入|
|失控线程能用掉多少 CPU|[Protected 的区间计费与比较中断](TIME_PROTECTION.md)以及[计费模型](../proof/SSMeter.lean)|比较事件到首次结算读数的硬件延迟界 Δ、计时源连续性和实际指令路径的覆盖|
|何时能进入另一个应用|调度记录和[实现路径](../arch/arm/quota.rs)|除结算外还需计入策略、清理、上下文保存、选择、MPU 更新和恢复。外设最终静止或安全输出另行计时|
|最少能获得多少服务|给定窗口的毛供应、[日历模型](../proof/SSCalendar.lean)及扣除入口损耗、系统与 IRQ 消耗的条件下界|持续就绪、账户有余额、锁和同应用干扰等条件。预算是额度上限，窗口内仍会有其他开销|

以下资料对应不同的负载与计数方法。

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

首次执行写入工程的 `.ss/realtime`。`Realtime.lean` 是待检查的自包含命题，`lean.log` 保存传递公理报告，`report.json` 包括输入摘要、工具链、任务行和结论。`--check` 从两份 TOML 和 SDK 模型重建命题，重跑 Lean，并比较报告与日志。`--strict` 要求每个任务都有条件时限证书，缺项或不足时返回 `SS427`。未加该选项时，进程成功只表示分析及所列证明检查完成。

[报告生成器](../tools/cli/src/realtime.rs)将范围标作 `CONDITIONAL_MODEL_ONLY`。`deadline_status` 和 `latency.status` 分别表示任务和周期采样条件的分析结果，`implementation_status` 与 `hardware_time_status` 保持 `UNKNOWN`。Protected 构建和显式启用 Lean 的工程会把适用的窗口、任务等命题写入 `Evidence.lean`。单独执行 `ss realtime` 不能替代 `ss build` 和 `ss verify`。业务期限未知不阻止检查操作系统自身的保护机制。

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

`wcet_ticks` 必须足以覆盖程序至完成调用的需求、分段取整和实作中的扣费偏差。在一次补充周期内，已对本线程扣费的 tick 加剩余工作不得超过这个声明，已对其他线程扣费的量不得超过其总声明。工作守恒、实际完成调用顺序、阻塞与中断界限未由源代码自动推导。采样计费下，分段执行可能在多个 tick 边界之间避开采样。实际硬件计费时，还需检查区间内被收取的系统调用及中断等成本，不能漏算或把同一项损耗当作额外供应。

对应实现见 [时间账户和窗口](../kernel/src/time.rs)、[异常入口](../arch/arm/entry.S)与[调度](../arch/arm/runtime.rs)。[台架最大样本](PERFORMANCE_HARDWARE.md)只描述测到的配置和负载。硬件 WCET 需另行约束最终机器码的路径及循环次数、指令与数据缓存、Flash 等待、总线争用、中断嵌套和外设响应。

针对各内核的优先级编码、线程栈帧、中断开销递推、计数器重装及回绕问题，见[跨架构时间验证](ARCHITECTURE_TIMING.md)。

## 从节拍到物理时间

本节讨论[周期采样模型](../proof/SSClock.lean)，对应 Standard 的节拍采样及 Protected 的 QEMU 代理语义。该模型可检查声明的计数周期、延迟及扣费算术，无法据此认证真实硬件比较路径。在 [Standard 双任务工程](../examples/realtime/system.toml)中，线程调用 `ss_kernel_job_complete`，并在下次释放时继续执行。配置采用 500 Hz 的周期节拍，不启用 tickless。运行以下命令分别重建配置命题和固件证据。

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

例如 `examples/realtime` 采用 16 MHz 标称频率、500 Hz 节拍和 15 MHz 的假设频率下界。由示例表中十项费用得到 P = 32000、L = 23100、B = 55099 个周期，向上取整得到 3,673,267 ns，满足该示例声明的 4,000,000 ns 目标。所有成本和频率下界均为教学假设，不能把这一结果填作实测时延、硬件 WCET 或 Protected 的 Δ。

**分段累计。** 在一次补充周期内，将执行划分为若干连续片段 [start, stop)。如果第 k 个理想边沿加上最迟响应时间不晚于 stop，则 k 不得大于 floor(start/P) 加该片段已扣的 tick。这是 `RtAccounted` 的假设。`rtSliceBound` 和 `rtFragmentBound` 证明，若总扣费不超过 Q，片段数不超过 K，累计执行量至多 Q × P + K × B 周期。此处 K 必须包括抢占、让出、等待和窗口关闭造成的重新进入，也要对整个应用的额度成立。`rtSubTickExample` 给出单个片段消耗 P − 1 周期而不扣费的反例。缺乏分段数上界时，不能将 Q 直接换算为物理占用上限。

## Protected 实板如何扣费

[镜像复核器](../tools/verify/src/lib.rs)为制品生成 `image.json`。检查 `time_enforcement`，无时间调度且无需计费时该字段可为 `null`。

|制品|字段及含义|
|---|---|
|启用时间调度的 Standard 或 Protected 仿真镜像|`source = SysTick`，`billing = tick sampling`。没有强制比较向量，硬件比较状态为 `N/A`|
|受支持 F407、G474、H743 的 Protected 普通镜像|`source = TIM5_CH1`，`billing = dispatch intervals`，专用 IRQ 50。`unit_counts` 为一个标称 tick 的计数。核对强制比较向量后，`hardware_status` 仍为 `UNKNOWN`，`proven_stop_bound` 为空|

在静态时钟树下，[区间入口](../arch/arm/quota.rs)按线程和应用账户余额中较小者给出授权，并受有效计数差范围限制。第一次处理该区间的 PendSV、SysTick、比较中断或故障路径读终点并结算。运行区间内的恢复尾部、用户指令、SVC 和被打断时间计入原线程及应用。结算后到下一次发放前的内核工作降低可用供应。[计费器](../kernel/src/meter.rs)分别保留两个账户的亚 tick 余量。普通切换、等待和重启不会自动补充额度。

在单个账户的一个补充周期内，令 T 为初始可用计数、Δ 为授权到期到结算的最大额外计数。若每次发放都要求账户还有余额，每个区间都被覆盖且只结算一次，各区间耗用不超过发放时余额加 Δ，并且周期内没有额外补充，[`intervalBound`](../proof/SSMeter.lean)给出累计耗用至多 **T + Δ**。该式对线程和应用分别成立，不能套到跨补充边界的任意滑动区间。模型没有给出 Δ 的硬件数值。须独立约束定时器编程与传播、异常入栈、可屏蔽中断关闭时间、更高优先级干扰及到结算时间戳的路径。

[墙钟实现](../kernel/src/wall.rs)在 SysTick 入口根据连续计数推进窗口和补充相位，每次最多补处理四个完整周期。有效相邻读数间隔需在 0 到 2³¹−1 个计数之间，不能漏掉一整圈。丢失整圈仅靠两次读数无法检测。详见[计费规则、时基错误和已归档样本](TIME_PROTECTION.md)。

## 判定与实测

`--strict` 会拒绝未知的任务时限、时限条件不足或已经声明却无法满足的停止条件。`--require-latency` 还要求具备合格的周期停止契约。两者配合使用。未填延迟字段时停止时间保持未知，缺少任务成本时停止界也无法代替时限证明。具备输入而不满足界限时，报告包含一条判据为假的 Lean 命题。脚本用比上界少 1 ns 以及响应成本恰好等于下一周期来验证拒绝分支。

[三板采样模型和台架样本对照](REALTIME_TARGETS.md)与 [TIM5 逐区间试验](TIME_PROTECTION.md#b5-计费与补充路径复测)各自保留原镜像和负载。`4e260a2` 的 [B5 原始记录](../tests/acceptance/checkpoints/B5.json)中，F407VE、G474RC、H743ZI 各 512 个区间，观测到的最大授权超额分别为 2382、2886、1886 个计数。它们是这三次采集的样本峰值，不能当作 Δ 或用户指令的最大额外执行时间。跨修订、缓存、设备组合或编译参数变化时需重新核对受影响路径。

无需实板的专项检查可分别执行以下命令。它们验证有限输入上的模型与实现一致性或向量检查，不能覆盖全部机器指令与硬件交互。

```powershell
python tests/acceptance/meter_model.py --json
python tests/acceptance/calendar_model.py --json
python tests/host/budget_timer.py --elf
```

[计费差分记录](../tests/acceptance/checkpoints/meter-B5.json)包含 3,627 行，范围为两线程和一个应用。[日历差分记录](../tests/acceptance/checkpoints/calendar.json)包含 4,992 行，覆盖迟到、跨圈、补充和释放等事件。复核时先比较记录的源码和工具摘要，再判断该证据可复用的范围。
