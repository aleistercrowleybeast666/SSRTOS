# 可信边界、需求追踪及证据复用

> 这是 A26 研究记录，按原版条件保留。当前设计请查[安全手册](SAFETY_MANUAL.md)、[保护能力](acceptance/PROTECTION.md)和[实现对应关系](VERIFICATION.md)。

本文件说明[差距报告](ASSURANCE_GAP.md)各命题怎样落到实现，以及何时应撤回原有结论。所有范围限于版本化证据，不构成独立批准。使用约束见[安全手册](SAFETY_MANUAL.md)。

## 从失效到工程检查项

下列风险针对通用平台。集成方应替换为实际任务危害分析，增加严重度、发生条件、任务模式、控制分配、责任人与独立审查意见。每个编号都要能在差距报告找到，反向路径保存在[证据索引](../tests/assurance/results/index.json)。

| 风险 | 可能的后果和触发条件 | 关联检查项 | 必查反例或判据 |
|---|---|---|---|
| H01 | 应用错误写入其他分区、伪造异常现场或影响特权执行 | P01 P03 B01 B02 B03 I01 F03 F05 Q05 | 边界回绕、映射重叠、错误上下文、平坦链接、向量错位、应用副本错位 |
| H02 | 压力下超时、耗尽后仍占用处理器、其他任务得不到供给 | P02 T01 T02 T03 T04 T05 T06 T07 T08 F02 F04 | 超限、窗口换相、零余量、异常阻塞、丢 tick、错误时钟假设 |
| H03 | 错误数据或遗留的设备事务跨代生效 | P04 P05 P06 P07 P08 P09 B04 B05 | 拒绝访问、重复暂停、待收消息、上次代数、DMA 忙、失效锁、复位后危险输出 |
| H04 | 新应用或工具变更使已有应用的证据失效 | I02 I03 I04 I05 F01 Q01 Q06 Q07 R01 | 丢失依赖、删除预算或权限字段、坏摘要、过期证明、配置与 ELF 不一致 |
| H05 | 同系列板卡或仿真证据被套用到另一设备 | R02 R03 R04 R05 R06 F03 O03 | 实际容量、外设路由、缓存域、探针干扰、模拟器身份、不同程序的样本混用 |
| H06 | 未覆盖代码、复杂路径或未经批准的制品被错误接纳 | Q01 Q02 Q03 Q04 Q05 O01 O02 O03 O04 | 复合判定缺口、未审查的 unsafe、依赖无授权、版本漂移、未完成长测或越界宣称 |

## 运行时边界

`TCB` 在这里指可信计算基。线程控制块属于被保护的数据，和本文件的术语含义不同。

| 部分 | 权限和信任 | 入口、资源与独立复核 |
|---|---|---|
| 引导、异常、内核 | 特权 MSP。拥有异常向量、调度、时钟、上下文、用户返回模式、资源分配、授权表和故障记录 | [entry.S](../arch/arm/entry.S) → [runtime.rs](../arch/arm/runtime.rs) → [调度器](../kernel/src/scheduler.rs)。检查启动向量、IRQ、可达符号、栈、反汇编及目标读回 |
| 平台与官方驱动 | 启用的特权服务和后端进入 TCB。包括平台寄存器、时钟、中断、总线、缓存和 DMA | [ARM 分派](../arch/arm/driver.rs) → [驱动管理器](../driver/src/lib.rs) → [STM32 实现](../platform/stm32/src)。检查实体、端点、操作、所有者、超时和静止条件 |
| 应用和社区驱动 | 启用 MPU 时使用非特权 PSP，单独链接，使用所在应用的授权。监督应用仍在应用侧，其逻辑对受监督者的安全有影响 | [ABI 入口](../arch/arm/syscalls.S)以 r12 传操作号。SVC 从运行线程和实际栈取身份与参数。用户提供的编号不授予权限。初始线程、监督关系与服务权限需人工复核 |
| 平坦 Standard | 应用及库均可影响特权执行，整个镜像必须可信 | 已拒绝注册包降级。直接把外部源码加入 `sources` 仍无法判断身份。混合信任应用不得用此路径 |
| 配置、构建器、链接器和复核器 | 不直接调度应用，但能决定最终 TCB 的内容或验证结论。配置数据会成为映像内的表 | [配置规则](../tools/config/src/validate.rs)、[输入采集](../tools/cli/src/inputs.rs)、[复核表](../tools/verify/src/tables.rs)、[ELF 检查](../tools/verify/src/lib.rs)。生成与检查共享部分定义，需要独立预期值及反例 |
| 系统外假设 | 硬件、启动链、调试访问、外部监控、物理时钟和工具主机由集成方控制 | 保留芯片勘误、板卡版次、接线、独立校准和授权。测试未验证防篡改启动、访问控制全链、故障后输出安全或应用正确性 |

## unsafe 与汇编的首轮复核

下表是具名路径的开发复核。完整待审清单在 [unsafe_asm.csv](../tests/assurance/results/unsafe_asm.csv)。后续每一项都需要关联配置、调用上下文、前置条件、未定义行为风险、同步、异常退出、编译结果与独立意见。

| 路径 | 本轮能支持的判断 | 待关闭项 |
|---|---|---|
| [MPU 初始化与切换](../arch/arm/mpu.rs) | `init` 要求至少 3 个区域，清除旧映射并初始化 RAM。`activate` 在屏蔽期间写代码、数据和栈保护，`CTRL=5` 保留特权背景区，使用屏障并写 CONTROL。仅非 Idle 用户线程设置 nPRIV | 不能由寄存器写序列推出硬件实际生效。验证冷启动、复位遗留、存储别名和错误路径 |
| [栈帧](../arch/arm/frame.rs) 与 [异常入口](../arch/arm/entry.S) | 只接受 `0xFFFFFFFD` 或 `0xFFFFFFED` 的线程 PSP。基本软件/硬件帧 36/32 B，扩展 100/104 B，另查 0 或 4 B 填充、8 B 对齐、32 B 底部保护及 xPSR、PC。保存前检查栈，恢复以 r1 中的内核副本赋 LR，跳过栈上副本 | 还要核对调用约定、异常嵌套、浮点实际堆叠、MSP 余量、延迟和所有失败出口 |
| [运行时独占状态](../arch/arm/runtime.rs) | SVC、SysTick、PendSV、IRQ 在屏蔽普通中断时访问内部可变状态。非线程来源错误返回在构造运行时可变引用前拒绝。返回基本帧时清浮点状态 | 必须证明不存在重入别名、特殊异常或 DMA 并发破坏。已识别的屏蔽点不能推算最长屏蔽时间 |
| [应用恢复](../arch/arm/apps.rs) | `finish_control` 消费待办操作，停止或重启时撤销传输、线程、等待、通知及端口，按启用功能清理对象。启动时清 RAM，恢复初值，重建栈并推进代数。用户线程不在内核栈执行回调 | `dma_active`、`transaction_open`、`shared_commit`、`foreign_lock` 传入策略的默认值为假。真实资源清理需另看取消、持锁、提交和后端故障。无法由模型推断它们均能被检测 |
| [DMA 和 SD](../arch/arm/driver.rs) | UART DMA 只复制调用线程当前有效栈范围内的 1–64 B 到内核暂存。持有事务票据，完成时先确认控制器空闲。取消后复查资源。SD 读需有效的 512 B 输出区且限定所有者与 LBA | 需要并发取消、清理失败及缓存实物测试。设备空闲、内核归还和线上发送完成是三个判据。H7 的缓存维护与 DMA 存储域须结合实际配置审查 |
| [故障归属](../arch/arm/mpu.rs) 和 [时间超限](../arch/arm/timing.rs) | 栈失效时不能取可疑 PC。故障读取检查应用或监督关系和 10 字输出区。超限事件 0x80/0x81 区分线程和应用，记录与恢复策略分离。重建作业遇已持锁或活动管理器会转停应用 | 异常记录中的 PC 与地址需结合状态解释。无不可丢失日志保证。停机等待不能保证外部动作停止 |

### P08 的证明责任

[示例](../tests/assurance/RecoveryExample.lean)用现有的 `beginChecked` 和 `finishCleanup` 区分两件事。运行中的应用可以持有资源，进入停止过程是为了撤销它们。确认资源可重新分配必须发生在撤销之后、复用之前。如果读回不漏报，并且直至复用没有旧一代的危险重新出现，`clearUntilReuse` 证明这个区间的四个危险位一直为假。`missedDma` 表示初始漏报，`staleRead` 表示初始值正确、随后出现新危险。这里的旧一代指被停止的应用实例。模型未证明 DMA 控制器行为、寄存器可见性、实际中断时序或物理安全输出。

不能仅在 `begin` 处把默认值换成当前忙位。它会让可正常撤销的操作在取消前就返回 Busy，并且改变暂停期间保留传输结果的契约。应按[接口语义](API.md)分别验证暂停、恢复、停止和重启，核对设备、完成通知、待处理事件、互斥锁以及对外提交的状态。原[Standard DMA 测试](../tests/hardware/stand/dma.c)和[无 DMA 的生命周期镜像](../tests/assurance/results/privileged.json)不能互相替代。

### 对实际机器码做了哪些检查

[binary.py](../tests/assurance/binary.py)读取三组最新非仿真 ELF 的节、程序头和符号，将加载内容与 BIN、[实板身份](../tests/assurance/results/targets.json)和[独立应用](../tests/assurance/results/admission.json)对应。验证每个系统初始 MSP、复位入口、保留向量、异常及外部 IRQ 目标、应用入口与栈位置、RX 和 RW 分段，以及每套三个 ABI 副本的 23 个调用桩。三板故障 PC `0x0801E120` 对应 worker 的 `UDF 0`。具体结果在[二进制记录](../tests/assurance/results/binary.json)。

针对 GNU Arm 反汇编逐项检查 SVC、PendSV、SysTick、外部 IRQ 与故障入口的直接调用目标，检查 PSP 装卸、CONTROL 写入同步、浮点清零源、WFI 后的停机回跳。每板在内核 `.text` 识别 7 处 `cpsid i` 和 5 处 `cpsie i`。故障处理共享恢复路径，停机没有正常返回，不能按数目配对计算耗时。每板 14 个反例在解析后的临时数据中执行，没有向设备写入变体。

该方法依赖所用 ELF、符号、反汇编工具和固定台架布局。未覆盖所有间接跳转、动态路径、运行时寄存器值、隐藏状态或硬件时序。不能把固定指令序列检查当作完整的目标码验证。

### 特权入口、屏蔽范围与停机

[特权引用复核](../tests/assurance/privileged.py)对同一批三份生命周期固件的 `.text` 执行 GNU Arm nm 和 objdump 检查。起点为复位入口，终点为浮点清零常量 `fp_zero` 的起始地址。每个起始地址计为一个标签，同址别名合并。入口不一定是独立函数。公开的[逐地址清单](../tests/assurance/results/privileged.csv)可在没有 ELF 时重算[汇总](../tests/assurance/results/privileged.json)，有 ELF 时还可重做反汇编对照。原始命令摘要绑定本次镜像配置。

| 生命周期固件 | 标签数 | 直接 BL 位置 | 六个入口的引用并集 | 仅 SVC / PendSV / 共用故障入口各自引用 |
|---|---:|---:|---:|---:|
| F407VE | 414 | 1,055 | 400 | 311 / 169 / 166 |
| G474RC | 414 | 1,055 | 400 | 311 / 169 / 166 |
| H743ZI | 420 | 1,063 | 406 | 317 / 175 / 172 |

复位、SVC、SysTick、PendSV、共用故障和外设 IRQ 入口的首条指令均为 `cpsid i`。每个标签保留全部直接调用和跨标签跳转。另纳入 PendSV 进入 `restore`、共用故障进入 `fault_entry` 的顺序执行关系。每个入口的引用图都能找到通往 `fatal` 的链。具体链见汇总的 `fatal_example`。每板 10 个变体检查异常别名、屏蔽、恢复、目标地址、跳表等记录缺失或更改时能否拒绝。

**本批固件不能用于普通外部 IRQ 响应计时。** 三份编译命令均未启用 `ss_dma`。[外设中断入口](../arch/arm/entry.S)调用[默认处理函数](../arch/arm/runtime.rs)后进入 `fatal(0x200 + irq)`。该路径屏蔽中断并在 `wfi` 后回跳，不会由软件自行回到正常调度。调用点后存在开中断指令也不能保证实际到达。未向物理板注入该中断。正常计时镜像必须先明确具体设备、授权中断源、清标志路径和可返回的处理函数。停机则另测独立监控与安全输出，不把它计作普通中断延迟样本。

**复核边界。** 按标签合并会纳入互斥分支。每板还有 8 处 TBB、14 处寄存器 BLX、4 处非 LR 的 BX 未解析，常规返回、栈恢复、数据指针、异常抢占及硬件触发也不能由直接调用图覆盖。图外 14 个标签包含空闲入口和格式化例程，不能据此当作不可达代码或从 TCB 删除。局部反向或原地跳转数量不说明循环次数。没有排除不可行路径，也没有给出正常工作时的最大不可抢占时间。

## 证明与代码的对应关系

[传递公理清单](../tests/assurance/results/proofs.json)记录每个模型的具名定理。以下每行从模型到代码都是待审的对应关系。已证明项只指 Lean 命题本身，有限执行和源码相似性提供另外的证据。

| 模型及具名定理数 | 对应代码或实验 | 成立的模型结论与未验证的外部输入 |
|---|---|---|
| [SSProof](../proof/SSProof.lean) 38 | [调度器](../kernel/src/scheduler.rs)、[保护](../kernel/src/protection.rs)、[应用](../app/src/lib.rs) | 覆盖基础队列、资格、窗口、授权、清理及重试策略。`boundedRetry` 不单独代表 u8 饱和实现。外设状态、调用方和临界区正确性待证 |
| [SSAssurance](../proof/SSAssurance.lean) 9 | [公开 Rust 生命周期 API 对照](../app/tests/assurance.rs)和[逐行比较](../tests/assurance/lifecycle.py) | `retryExact`、`saturatedBoundary`、`hazardQuarantines` 等约束计数、拒绝和隔离。6 种阶段 × 5 种请求 × 16 组危险位，256 个上限 × 257 个先前次数。硬件采集仍见 P08 |
| [SSReady](../proof/SSReady.lean) 33 | [位图及优先级选择](READY_QUEUE.md)、[重放](../tests/performance/ready_report.py) | 在队列形状正确、成员唯一且掩码有效时，`rqLinearCost` 限制检查数，两个循环各不超过预留线程数。由此不能推出指令周期 |
| [SSFrame](../proof/SSFrame.lean) 16 | [帧检查](../arch/arm/frame.rs)、[汇编](../arch/arm/entry.S)、[ELF 审查](../tests/assurance/binary.py) | `ctxBounds`、`ctxRoundTrip` 等覆盖布局及往返的离散模型。异常真实入栈、PSP 内容、一致的 ABI 和物理 RAM 仍须确认 |
| [SSPartition](../proof/SSPartition.lean) 9 | [架构调度探针](../tests/architecture/run.py) | `probeEight`、`probePeriodic` 等约束指定八节拍序列与重复。仿真包含代理 CPU，不能泛化到所有任务及芯片 |
| [SSDispatch](../proof/SSDispatch.lean) 17 | [调度采集](../arch/arm/dispatch_trace.rs)、[SSP1 解码](../tests/hardware/schedule_trace.py) | `dispatchCounts1024` 和编码重建针对固定轨迹。时间戳、计量干扰及程序正确性不由此证明 |
| [SSRealtime](../proof/SSRealtime.lean) 16 | [时间资格](../kernel/src/time.rs)、[时间证书](REALTIME_TARGETS.md) | `rtExactMinimum`、`rtTraceSupply`、`rtDeadline` 给窗口供给和条件可行性。实际释放相位、最坏需求与阻塞上界待证 |
| [SSClock](../proof/SSClock.lean) 10 | [超限处理](../arch/arm/timing.rs)、[时间核算](../tests/assurance/timing.py) | `rtBeforeNextEdge`、`rtEpochBound` 约束成本给定且响应未跨下个边沿时的采样和分段累计。需证明最低频率、实际片段数、无丢 tick 及每项成本 |
| [SSArch](../proof/SSArch.lean) 23 | [架构相关时间契约](ARCHITECTURE_TIMING.md)及[场景](ARCHITECTURE_TARGETS.md) | 中断到达、计时器回绕、忙期与响应递推受约束。控制器、路由、优先级、实际输入和总线成本由平台提供 |
| [SSJob](../proof/SSJob.lean) 8 | [链接后任务路径](../tests/performance/job_report.py)及[实板任务对照](../tests/performance/jobs_hardware.py) | `jobPathBound`、`jobCycleBound` 等在选定路径与给定成本下成立。未知指令、SVC 实现、抢占和存储器时序不能从用户代码片段推出 |
| [SSBlocks](../proof/SSBlocks.lean) 23 | [所有权](../comm/src/leases.rs)及[固定块](../arch/arm/blocks.rs) | FIFO、代数、持有者和撤销针对原子操作。不能阻止同应用 C 裸指针继续使用旧地址 |
| [SSBuffers](../proof/SSBuffers.lean) 11 | [缓冲实现](../comm/src/buffer.rs)及[传输](../comm/src/transfer.rs) | 长度、两段复制、截断、重试和等待集掩码。假定容量、索引、并发与复制边界正确 |
| [SSEvents](../proof/SSEvents.lean) 14 | [事件实现](../comm/src/events.rs)及[验证说明](IPC_VERIFICATION.md) | 给定拓扑和原子发布，检查合并、有序性和无自发事件。拓扑生成、实际发布时序及消费者语义需复核 |

## 复杂度、覆盖与来源

[扫描器](../tests/assurance/review.py)按每个 C/Rust 函数初值 1，计条件、循环、短路、Rust `?`、let-else、match 分支及守卫、C case 与条件表达式等。排除识别到的测试代码，按配置并集计数。保留[完整函数清单](../tests/assurance/results/functions.csv)。下一轮按安全关键可达性排序，再用展开后源码和目标控制流复核。暂不折算成合格率。

| 范围 | 函数 | 超过 15 | 最高估计 | 优先审查 |
|---|---:|---:|---:|---|
| 公共组件 | 377 | 0 | 15 | 互斥、动态槽位、调度一致性及 UDP 决策拆分后的时序、栈与回归 |
| ARM 和平台 | 274 | 24 | 69 | `service_call` 69、`ipc_call` 58、F407 `transfer` 55、SD `step` 53、`driver_call` 45，按实际启用的特性裁剪 |
| SDK | 129 | 1 | 66 | Shell 解析。启用时核对命令、错误返回与异常输入 |
| 其他端口 | 42 | 2 | 24 | 迁移时复核上下文及中断模型 |
| 工具 | 283 | 78 | 287 | 配置、验证、构建路径和共享算法的共同失效。工具单独评价 |

[C 测试](../tests/assurance/c_coverage.py)保留每种配置的条件和分支计数。单路由时循环到达上限，写入器错误状态对对应复合条件的独立影响未展示。双路由能覆盖该条件，但不能回填单路由记录。Rust 试验性插桩工具组合出现访问异常，未形成覆盖率报告。需求级判定对、穷举输入和 Rust 普通分支覆盖均不能替代缺失的编译器 MC/DC。未把任何项认定为可豁免。

## 四类证据与增量判据

[分层规则](../tests/assurance/layers.py)面向当前四个目标、固定输入范围和列出的官方驱动。以规范化 JSON 和 SHA-256 组合上游摘要。文件集合或规则不兼容、丢键、摘要异常时撤销全部候选。旧证据即使内部一致，也须核来源和评审基线，不能据其跳过集成。

| 级别 | 可参考的证据 | 失效示例与本版处理 |
|---|---|---|
| 公共 | 核心状态机、模型、配置及验证实现、SDK、工具策略 | 调度器或受控构建策略变化导致全部 56 个键失效，停止跨目标继承 |
| CPU | M3、M4、M7 异常 ABI、帧和架构轨迹 | 共用 ARM 入口变化影响 55 个键。H7 缓存实现变化影响 M7 及其下游 14 个键。仅配置相同也需确认 CPU 修订和 FPU |
| MCU | 板型、数据库、芯片文件、启动与中断、实际内存和设备 | 独立 F407、F103 或 G474 的目标文件变更影响对应 13 项。数据库沿用 `stm32f407vg` 和 `stm32g474re` 系列条目，按实际 VE、RC 容量和实验限制收窄 |
| 官方驱动 | GPIO、UART、UART DMA、SPI、I2C、CAN、计时器、模拟量、Flash、SD 的[资源契约](../tests/assurance/driver_contracts.json)和[权限对照](../tests/assurance/contracts.py) | 泛用驱动层变化影响 48 项。单个家族的契约变化影响 4 个候选及 8 个集成实例。候选键可以保留“该平台不支持”的结论，不表示设备已获准使用 |

另设每板的实板构建和仿真两个集成实例。单个实例目录中的工具链、命令、配置、内核装载内容或应用摘要漂移会使该实例失效。工具来源或工程级策略发生变化时，人工扩大到所有使用该工具链的实例。板级时钟、电压、缓存、链接顺序、DMA、并行任务和调试条件的变化必须由集成方主动登记，不能只依赖仓库 diff。

### 一个应用改动后

1. 保存上次基线与签署范围，运行 [impact 示例](../examples/incremental/README.md)。核对双向字段差异、头文件和编译单元闭包。源变更即使生成相同 BIN，仍要审查需求与来源。
2. 按[应用复核记录](../tests/assurance/results/admission.json)分别核 ELF、BIN、内核载荷、分区、栈、系统窗口、权限和监督关系。给每个应用另列输入范围、输出时效、失效行为、资源与共享干扰上限。核对所有受影响的生产者、消费者和监督者。
3. 对照 [delta 记录](../tests/assurance/results/delta.json)的做法，保留不同的最终 ELF，按地址解释每个变化。未知依赖、工具变化、额外权限、改变协议、预算、时钟、布局或调度策略时升级为全量复核。相同字节不能证明流程或运行环境等价。
4. 重算系统资源和模型输入，补集成、拒绝、并发干扰及目标回归。独立审查人注明复用、补测、拒绝及剩余假设。软件不会把材料标成已批准。批准记录另受版本控制，不能反过来修改历史样本。

### 复用契约的条件证明与一个反例

独立的 [Incremental.lean](../tests/assurance/Incremental.lean) 导入 `SSRealtime`，不进入固件生成的工程证书。[重放器](../tests/assurance/incremental.py)核对 10 条附加定理及其公理、48 组成本组合和 CLI 的实际判定，结果见[增量证据](../tests/assurance/results/incremental.json)。

- `Refines new old` 要求旧客户可提供的输入仍被接纳，在这些输入上新承诺蕴含旧承诺，要求的权限不增加。若已另证新实现满足新契约，`preservesOldContract` 与 `coversClientInputs` 推出旧契约和旧客户在所建模输入、输出上的性质。新增权限、丢失已接受输入、引入原先禁止的输出各有反向定理。没有在断言实际二进制满足这些前提。输出历史未编码的重入、外部副作用与时序仍须单独处理。
- `peerFitsExactly` 与 `peerDeadline` 要求原始供给已足、窗口和补充不变，额外干扰不得大于受影响任务自身的余量。使用 `rtDeadline` 时仍须满足轨迹有效、实际执行、阻塞、IRQ 和内核成本等假设。
- 以[双任务配置](../examples/realtime/system.toml)中 1–6 tick 的高优先级成本与 1–8 tick 的低优先级成本组成 48 对。Python 独立枚举主帧的 40 个起点，得到净供应 8 和 10 tick。Lean 与枚举结果相同，33 对均满足条件、15 对仅高优先级满足。这里的组合是数学输入，未进行 48 次板测。

| 声明的采样、调整成本 | 含干扰与阻塞的需求 | 结果 |
|---|---|---|
| 3、6 | 4、10 | 原始条件成立，低优先级已无余量 |
| 4、6 | 5、11 | 只有采样任务继续满足。严格重放给出 `SS427` |
| 4、5 | 5、10 | 复用上一份报告被 `SS426` 拒绝，新证书有两项条件结论 |

降低调整任务的声明值仅为验证执行成本变化怎样传播的模型用例。真实工程必须先实现并证明成本下降。不能为了通过验证而缩小申报值。判据不满足只说明给定充分条件无法证明时限，并不预言某次物理超期。
