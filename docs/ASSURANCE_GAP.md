# SSRTOS V0.1 软件保证差距及验证报告

> A26 历史评估。下文拒绝构建的条件与旧版标签按原始版本保留。现行模式、使用条件及验收结论请查[当前矩阵](acceptance/MATRIX.md)和[工程报告](acceptance/ENGINEERING.md)。

**2026-12-20 · 工程评审版 · 尚不能承担航天或工业安全功能**

F407VE、G474RC、H743ZI 都能构建、烧录并运行隔离开发镜像，且完成了本轮故障与应用生命周期短测。正式 Protected 仍以 `SS403` 拒绝构建和验证。开发镜像状态为 `PROTECTED_DEV_UNVERIFIED`。F103C8 只走 Standard。没有给任何镜像签发合格结论，也没有申请认证。

共 49 项，其中 **已验证 10 项、部分验证 29 项、未验证 8 项、不适用 2 项**。这些数字用于跟踪工作，不代表安全通过率。

最先需要补的三项是不可抢占区与外部停机路径的时间界、平台层特权代码及 DMA 的独立审查、任务级危害到测试和覆盖率的闭环。现在可以开展独立应用复核和差异验证。能否复用证据，仍取决于新任务的假设、共享资源、集成环境及独立复核意见。

[离线筛选 49 项](ASSURANCE_GAP.html) · [安全手册](SAFETY_MANUAL.md) · [复核与重放](../tests/assurance/README.md) · [可信边界和模型对应](ASSURANCE_CASE.md) · [长期验证计划](LONG_VERIFICATION.md) · [证据索引](../tests/assurance/results/index.json) · [开发记录](STATUS.md)

## 基线与判读

- 起点为 `145a41e`。首次生命周期用例源版 `ed1c65b`，变更后固件源版 `5029f77316910748582f123424f0b057c916ec16`。后续验证代码、数据及文档按其所在 Git 提交判读。见[前后装载数据](../tests/assurance/results/delta.json)与[八个目标镜像](../tests/assurance/results/targets.json)。已生成的旧版 Windows 工程包和固件包不在新基线内。
- **已验证**只确认该行限定的命题、制品和条件。**部分验证**表示有对应实现、模型或观测，仍有关键前提未关闭。**未验证**表示缺少足以支持该项判断的证据。**不适用**只说明当前配置或本轮范围不含此项目。未执行的必要试验列为未验证。
- 145 份[物理记录](../tests/hardware/results)包括既往版本、同一镜像的多次观测、刻意故障及分段长测。本轮增加 7 份，其中 1 份 H743 通信、3 份生命周期和 3 份变更后复测。旧记录按各自 ELF 复用作场景和历史对照。不得把 145 当成独立试验次数或最新固件的覆盖数。
- 本文的编号是 SSRTOS 工程检查项。独立重算、分离进程和外部使用者能复核，并不能建立组织上的独立性。当前没有任务方的危害分级、独立批准、工具鉴定、正式偏离许可或适航/功能安全结论。

### 参考依据和采用程度

| 参考资料 | 本轮采用的工程做法 | 仍由任务方决定 |
|---|---|---|
| [NASA NPR 7150.2D 第 3 章](https://nodis3.gsfc.nasa.gov/displayDir.cfm?Internal_ID=N_PR_7150_002D_&page_name=Chapter3)、[第 4 章](https://nodis3.gsfc.nasa.gov/displayDir.cfm?Internal_ID=N_PR_7150_002D_&page_name=Chapter4)及[第 5 章](https://nodis3.gsfc.nasa.gov/displayDir.cfm?Internal_ID=N_PR_7150_002D_&page_name=Chapter5) | 依据 3.7.4（SWE-219）和 3.7.5（SWE-220） 对已识别安全关键组件取 100% MC/DC 及圈复杂度不超过 15 为评审目标。追踪版本、更改和复验 | 适用分类、关键组件集合、偏离的理由和有权审批人。不能以项目平均数或此报告豁免 |
| [NASA-STD-8739.8B](https://standards.nasa.gov/standard/NASA/NASA-STD-87398) | 区分开发自验、软件保证、安全分析和独立验证与确认（IV&V） | 建立独立人员、技术及组织安排，审查危害控制有效性 |
| [ECSS-E-ST-40C Rev.1](https://ecss.nl/wp-content/uploads/2025/05/ECSS-E-ST-40C-Rev.1%2830April2025%29.pdf) 5.2.4.7–8、5.8、5.10 | 复用约束、安全需求、验证活动、变更与回归 | 任务工程基线、验证计划、运行维护及验收 |
| [ECSS-Q-ST-80C Rev.2](https://ecss.nl/wp-content/uploads/2025/05/ECSS-Q-ST-80C-Rev.2%2830April2025%29.pdf) 5.6、6.2.7、7.3.4 | 复用文件、适用性比较、补充鉴定、工具与产品分开评价 | 对每个复用项形成审查档案、已知问题评估和接受决定 |
| [FAA AC 20-170A 第 4 章](https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_20-170A.pdf) | 参考其对 DO-297 的公开说明，按平台、应用、集成及变更分别保留证据，检查健壮分区与组合影响 | 未逐条审定 DO-297，未建立航空批准或信用转移关系 |
| [IEC 61508-3:2010](https://webstore.iec.ch/en/publication/5517) | 工业方向保留软件安全生命周期、配置、故障响应与变更资料 | 安全功能、风险分配、硬件失效、独立审查和 SIL 均未评定 |

## 需求、实现、实验与缺口

### 1. Protected 隔离和生命周期

| 编号 | 状态 | 要求和可复核结果 | 残余风险与关闭条件 |
|---|---|---|---|
| P01 | 部分验证 | 空间隔离。每应用单独链接，非特权 PSP、代码只读可执行、数据禁止执行、当前栈底 32 B 保护。见 [MPU](../arch/arm/mpu.rs)、[帧检查](../arch/arm/frame.rs)和[三板内存工况](TEST_REPORT.md) | 同应用线程共享 RAM，不能检出区内所有越界。还需对每份映射、别名、异常嵌套和厂商勘误复核 |
| P02 | 部分验证 | 时间隔离。[预算与窗口](../kernel/src/time.rs)及[超限策略](../arch/arm/timing.rs)对照三板各 5 个预置事件，见 [F407 记录](../tests/hardware/results/f407ve-timing.json)。重新激活不额外补充预算 | tick 采样难以覆盖亚节拍切换、屏蔽中断和总线竞争，见 T01–T08 |
| P03 | 部分验证 | 设备隔离。覆盖未授权定时器访问、权限组合及 DMA 保留区，见 [G474 记录](../tests/hardware/results/g474rc-device.json)和[边界对照](../kernel/tests/assurance.rs) | 对每种设备再核对可达寄存器、DMA 主设备、缓存、复位与在途事务 |
| P04 | 部分验证 | 通信隔离。[三应用场景](../examples/protected_access)核对拒绝及旁路应用的独立进展。[H743](../tests/hardware/results/h743zi-access.json)记录 36 次拒绝，候选应用 tick 260 触发预置 UDF，随后队列与独立计数又推进 28 轮 | 仅覆盖配置所列通道。合法但错误、过时、乱序或高频消息仍须由应用和集成方处理 |
| P05 | 已验证 | 指定故障现场。[主机](../kernel/tests/assurance.rs)在 8 槽环中写 17 条并核对十字段与时间回绕。三份[短测](../tests/hardware/stand/lifecycle/supervisor.c)均取得第 1 代 worker 的 UsageFault，tick 200、CFSR 为 0x10000 | 结论限该异常和记录结构。保存点是 RAM，异常栈不可读时不能相信 PC |
| P06 | 已验证 | 指定暂停、恢复和重建序列。三板各暂停两帧，恢复连续两帧，核对故障停止、带积压消息重启、停止再启动三次清理以及第 4 代心跳，见[下表](#本轮三板验收)和[工作线程](../tests/hardware/stand/lifecycle/worker.c) | 暂停不会停止外设、时钟或回滚已经输出的数据 |
| P07 | 已验证 | 通用重试策略按旧计数判定再饱和累加。[Rust](../app/src/lib.rs)和 [Lean](../proof/SSAssurance.lean)在 480 组控制输入和 65,792 组重试输入逐行相同，含 limit=255、prior=255。见[记录](../tests/assurance/results/lifecycle.json) | 仅为离散策略。ARM 默认上限仍为 2 |
| P08 | 部分验证 | 重建前清理线程、端口、动态对象和锁。见[清理条件示例](../tests/assurance/RecoveryExample.lean)、[生命周期实现](../arch/arm/apps.rs)、[DMA 取消](../arch/arm/driver.rs)与[三代恢复](../tests/hardware/results/h743zi-recovery.json) | `finish_control` 传入 `Hazards::default()`。未建立全部危险标志与真实资源的一一对应。应在忙、超时、取消与提交交错时验证拒绝或隔离 |
| P09 | 未验证 | 不可归属故障、内核故障或异常栈失败后，[停机路径](../arch/arm/runtime.rs)没有物理输出安全状态证据 | 需要独立监控、复位原因与断电可保留故障日志，并测量执行器安全状态的端到端时限 |

### 本轮三板验收

生命周期台架使用内部时钟、500 Hz 节拍、每帧 40 tick、两个 20 tick 窗口，不配置外部引脚。worker 在第 6 帧发送后执行 UDF。supervisor 检查旧队列已空，分别核对显式重启和停止后的重新启动。两次读回间隔设置 2.86 s，采样期间进度列为轮数和 tick 的实际差值。程序成功的条件包括发生指定故障。一次故障不构成失效率统计。

| 实板与记录 | 最新 ELF 前缀 | Flash / 预留 RAM，B | 进度 | 读回 |
|---|---|---:|---:|---|
| STM32F407VET6 [首次](../tests/hardware/results/f407ve-lifecycle.json) · [复测](../tests/hardware/results/f407ve-lifecycle-delta.json) | `3edee92b361a270c` | 58,069 / 50,224 | +36 / +1,440 | 暂停快照 |
| STM32G474RCT6 [首次](../tests/hardware/results/g474rc-lifecycle.json) · [复测](../tests/hardware/results/g474rc-lifecycle-delta.json) | `9ca805b85ade1386` | 58,149 / 50,224 | +36 / +1,440 | 暂停快照 |
| STM32H743ZIT6 [首次](../tests/hardware/results/h743zi-lifecycle.json) · [复测](../tests/hardware/results/h743zi-lifecycle-delta.json) | `a259daf383bb53d0` | 60,061 / 50,224 | +37 / +1,480 | 不停核 |

三板均经 DAPLink/SWD 读回核对装载段。暂停调试会干扰墙钟。表内内存含测试和应用资源，不能当作最小内核大小。F407、G474 的旧通信测试与 H743 的本轮通信测试记录时间不同，不能强行合成相同故障 tick。

### 2. 可信计算基及驱动

| 编号 | 状态 | 要求和可复核结果 | 残余风险与关闭条件 |
|---|---|---|---|
| B01 | 部分验证 | 可信计算基（TCB）包含内核、异常/MPU/SVC、平台初始化、中断、官方特权驱动和生成表。已按[信任边界](ASSURANCE_CASE.md)抽查调用路径，另查[三份实板 ELF](../tests/assurance/results/binary.json)的 382 个向量条目、装载权限、屏蔽指令及现场恢复片段。[直接引用清单](../tests/assurance/results/privileged.csv)逐板列出 414 / 414 / 420 个代码标签 | 每板仍有 26 处间接转移待复核。需审查异常、数据指针、插桩和编译器运行库，不能以直接引用排除可达性 |
| B02 | 已验证 | 经 `apps.drivers` 注册的包必须使用 MPU 和设备权限。[导入及构建反例](../tests/host/packages.py)验证缺失或降级时拒绝。[示例](../examples/driver/system.toml)已迁移 | 仅保证该配置入口。混合 C/Rust 包仍与宿主应用共享权限、CPU 和内存 |
| B03 | 部分验证 | [独立复核工具](../tests/assurance/admission.py)拒绝将 Standard 作为 Protected 接纳。分离构建的用户程序在应用分区内执行 | 平坦 Standard 可编入任意 `sources` 并在特权态执行。源码来源不能靠包名判断，禁止将其用于混合信任部署。需有经审查的构建来源和部署白名单 |
| B04 | 已验证 | [权限对照](../tests/assurance/results/drivers.json)覆盖 26 个公开驱动调用的 ARM SVC 号、构建授权和 25 个操作的运行时权限。UART DMA 完成另按身份与票据核对 | 限列出的表和入口。设备检查入口、各分派分支与寄存器访问还须联合复核 |
| B05 | 部分验证 | [十类官方驱动契约](../tests/assurance/driver_contracts.json)逐项声明资源、端点、调用时间行为、DMA 和故障处理 | 均无经确认的最坏执行时间。需要每板的时钟上界、总线异常、共享资源、IRQ、输出失效与故障注入记录 |

### 3. 应用独立性和变更

| 编号 | 状态 | 要求和可复核结果 | 残余风险与关闭条件 |
|---|---|---|---|
| I01 | 已验证 | 三份固件、六个应用按地址核对独立 ELF 和 BIN 身份、装载副本、分区、权限与预算，逐板拒绝 23 种变体。见[应用记录](../tests/assurance/results/admission.json)和[36 项本机镜像复核摘要](../tests/assurance/results/specimens.json) | 只验证相符性。没有验证每个应用的业务正确性、来源及执行时间 |
| I02 | 已验证 | [增量回归](../tests/host/incremental.py)与[影响分析](../tools/cli/src/impact.rs)区分头文件依赖、消费者、无关应用、权限、预算和工具链差异，覆盖字段删除和 `system.self_test`。八项重算摘要后的异常材料被拒绝 | 共享服务、物理环境、编译器可信性和未声明依赖仍需独立调查 |
| I03 | 部分验证 | [前后对比](../tests/assurance/results/delta.json)中三板各自的两个应用 ELF、BIN、已解析配置、工具链和项目证明不变。整机 BIN 各变动 33 B，可对应调度器 32 个源码位置的行号变化 | 未证明机器指令等价。配置、平台、驱动仍可编入共同镜像，更换其中一个仍需再链接、对照段和实板回归 |
| I04 | 部分验证 | [四层失效试验](../tests/assurance/layers.py)验证相同基线和 21 个变体。[替换契约](../tests/assurance/Incremental.lean)证明给定输入、输出、权限和负载假设下的复用条件。新增、删除、破损或范围不明时保守失效 | 摘要用于定位，无法证明授权来源。缺独立批准、受控保存和真实任务下变更影响的双向审查 |
| I05 | 未验证 | [复核材料](../tests/assurance/results/admission.json)中 `approved`、来源审核、假设审核均为 false | 任务方应由未参与开发者复核应用需求、外部保证、测试合理性、接口变化对其他分区的影响并签署意见 |

### 4. 实时性

[八项保证的条件、分析方法和仪器要求](TIMING_BOUNDS.md)区分执行成本、响应、误差和最小供应。下表按 **F407VE / G474RC / H743ZI** 排列。除另注外单位是 CPU 周期，均为历史 Standard 镜像的观测最大值。11 个不同 ELF 的原始数据经[离线重算](../tests/assurance/timing.py)，结果在[时间账本](../tests/assurance/results/timing.json)。硬件未接独立校准时钟。区间相互重叠，不得相加。以下八项仍缺少覆盖目标配置全部允许工况的硬件界，T08 考查供应下界。

| 编号 | 状态 | 要求和可复核结果 | 残余风险与关闭条件 |
|---|---|---|---|
| T01 | 部分验证 | 上下文切换。1 kHz、MPU 开启、每项 32 个样本的 [switch](PERFORMANCE_HARDWARE.md) 为 11,629 / 12,019 / 17,196，包含可选恢复处理 | 不是纯寄存器保存与恢复时间。补齐异常入口到目标线程首指令，区分浮点、栈、缓存和调度路径 |
| T02 | 未验证 | 外部中断响应。[SysTick 相位](PERFORMANCE_HARDWARE.md)为 6,435 / 12,354 / 17,931，只说明内部采样相位。本轮生命周期固件的[外设 IRQ 默认停机](ASSURANCE_CASE.md) | 另建有正常返回路径的计时镜像，需要外部触发边沿到 ISR 入口、嵌套与屏蔽条件、测量扰动和校准不确定度 |
| T03 | 未验证 | [最大不可抢占时间](TIMING_BOUNDS.md)。每板在[汇编](../arch/arm/entry.S)和 Rust 代码中共识别 7 处屏蔽、5 处解屏蔽。[六类入口的直接引用](../tests/assurance/results/privileged.json)均涉及无正常返回的停机路径。[模型](../proof/SSClock.lean)将开销视为输入 | 分开正常调度和停机工况。逐项界定临界区、优先级、设备轮询、可屏蔽 IRQ、NMI 及线程调度阻塞 |
| T04 | 部分验证 | IPC。1 kHz 的[发送主体](PERFORMANCE_HARDWARE.md)通知 301 / 357 / 735，队列 313 / 372 / 951。[另一无 MPU 镜像](LATENCY.md)各 256 轮，通知前到等待者恢复 F407 为 616，G474 为 677 | 缺 H743 同口径、Protected 端到端、队满/阻塞/高竞争路径界 |
| T05 | 部分验证 | 预算耗尽。1 kHz 的 [budget_stop](PERFORMANCE_HARDWARE.md) 从最后计费 tick 的 Rust 入口到选择其他上下文为 3,375 / 3,684 / 8,326。500 Hz [分区轨迹](DISPATCH.md)各 384 次耗尽时入口到分派最大 2,674 / 2,904 / 6,737 | 未包含首次超用至检测、全部恢复及物理停机延迟。不能把不同负载合并 |
| T06 | 部分验证 | 时间窗口。三份 [SSP1](../tests/hardware/schedule_trace.py)各 1,024 tick 与期望序列一致。各 895 个可计数活动间隔减标称周期后为 −1…+2 / −1…+3 / −2…0 | 排除可能门控 DWT 的空闲区间。此差值不是绝对边界相位误差，须用外部基准量实际窗口起止和漏 tick |
| T07 | 部分验证 | 故障恢复。旧版 [restart](PERFORMANCE_HARDWARE.md) 内部区间 12,052 / 12,506 / 21,909。新开发固件的[重建](../tests/hardware/stand/lifecycle/supervisor.c)确认代数和清理 | 故障发生到首次安全输出的完整时间未知，需包含外设静止、检查、降级、授权和业务重建 |
| T08 | 部分验证 | CPU 供应。[双任务时间模型](REALTIME_TARGETS.md)中 30、32 tick 时限各至少分到 12、14 tick，减预留 4 后为 8、10，需求 4、10，余量 4、0 | 只对同步同帧释放等假设成立。低优先级无额外余量，实际抢占、阻塞、执行成本和独立抖动未封闭 |

**条件模型上界**。500 Hz 示例中假设最低 15 / 15 / 60 MHz、每 tick 32,000 / 32,000 / 128,000 周期、无漏 tick 且中断、内存、屏蔽和分派成本有界。模型用采样等待 `P−1` 加响应 `L`，合计 55,099 / 55,099 / 220,399 周期，向上取整为 3,673,267 / 3,673,267 / 3,673,317 ns，低于示例声明的 4 ms。物理成本未建立，不能把 4 ms 写为本系统保证。[增量反例](../tests/assurance/results/incremental.json)把高优先级声明成本从 3 增至 4 tick，保持低优先级为 6 tick。高优先级自身仍通过，低优先级需求则变成 11 tick，超过净供应 10 tick，严格检查拒绝。这个例子说明本任务的余量不能直接分配给同窗口中的其他任务。没有实测到硬件超期。另见[同一双任务程序的插桩观测](JOB_MEASUREMENTS.md)，每板每线程 32 次。任务执行观测和模型供应是不同问题。

### 5. Lean、Rust、汇编和硬件

| 编号 | 状态 | 要求和可复核结果 | 残余风险与关闭条件 |
|---|---|---|---|
| F01 | 已验证 | [Lean 清点](../tests/assurance/results/proofs.json)覆盖 13 个根模块、227 条按现有声明约定命名的定理。逐一查询传递公理，限 `propext`、`Classical.choice`、`Quot.sound`。缺项、重复、错误名称和额外公理等 5 项对照被拒绝 | 本行只说明模型通过。独立的[增量验证](../tests/assurance/results/incremental.json)另有 10 条具名定理。每份生命周期工程的 135 条包含重复的基础定理，不能与 227 相加 |
| F02 | 已验证 | [就绪队列对照](../tests/performance/results/ready-grid.json)重放 4,096 组决策、32 个胜出位置、12 个反例及 150,000 次 Rust 状态转换。生命周期对照见 P07 | 有限对照不穷尽所有调度、异常或并发状态 |
| F03 | 部分验证 | [16 个 QEMU 配置](SCHEDULER_TRACES.md)每个 1,024 tick、512 次切换，均拒绝错误上下文。支持浮点标记的用例还有 S31 错误对照。M 系列接入实际汇编和帧检查 | 存在代理 CPU。R 系列与 RISC-V 是调度探针，不能视作完整平台适配或物理时序证据 |
| F04 | 部分验证 | [SSJob 路径](JOB_PATHS.md)覆盖两个任务的已链接 Thumb 片段到下一次工作结束或睡眠请求。实板插桩另比应用代码字节 | 缺完整指令语义、所有调用路径、异常和缓存干扰。内核、SVC 与驱动没有整体目标码上界 |
| F05 | 未验证 | [模型和实现映射](ASSURANCE_CASE.md)已标明精化义务 | 缺贯通 Lean、Rust、链接布局、异常汇编、芯片与环境的机器检查精化链。编译器及运行库语义保持未知 |

### 6. 软件质量、来源与追踪

| 编号 | 状态 | 要求和可复核结果 | 残余风险与关闭条件 |
|---|---|---|---|
| Q01 | 部分验证 | 本表编号关联实现、证据及缺口，[索引检查](../tests/assurance/check.py)检查编号、路径与摘要。[风险表](ASSURANCE_CASE.md)列出反向关联 | 仍缺真实任务危害、软件级派生需求、验证负责人、失效分析、独立签署与偏离处置 |
| Q02 | 部分验证 | LLVM 23.1.8 [主机 C 插桩](../tests/assurance/results/c_coverage.json)。单路由 Shell 的 MC/DC 条件 92/93，分支 304/319。双路由 93/93、305/319。社区 MAX6675 2/2、10/10。内存助手无复合判定，分支 14/14 | 单路由缺 `ss_shell.c:255:41`。不同配置分开，不能合并成全覆盖。0/0 不计 100%。需完成不可达性分析和目标配置覆盖 |
| Q03 | 未验证 | [Rust 主机测试](../tests/assurance/results/host.json)及 [策略对照](../tests/assurance/lifecycle.py)能检查部分条件的独立效果 | 没有可接受的 Rust 内核 MC/DC。试验性覆盖工具组合出现访问异常，结果全部排除。还需确认工具版本、判定语义、宏展开、源与目标码差异及汇编路径 |
| Q04 | 部分验证 | [源代码估算](../tests/assurance/results/review.json)共 1,105 个函数。原 6 个超限公共函数拆分后，公共 377 个最高 15。仍有 105 个超过 15，ARM/平台 24、SDK 1、其他端口 2、工具 78 | 见[逐函数清单](../tests/assurance/results/functions.csv)。先处理特权可达的 SVC、IPC 和设备分派。该口径为语法树估算，不包含宏展开或生成代码，不能签发豁免 |
| Q05 | 部分验证 | [249 个复核位置](../tests/assurance/results/unsafe_asm.csv)包括 unsafe、FFI、可变静态及汇编，已抽查异常帧、MPU、SVC、DMA 和恢复 | 不是 249 个缺陷或 249 个已审结项。需按目标展开特性，逐项跟踪不变量、调用者、别名、同步、反汇编与独立意见 |
| Q06 | 部分验证 | [受控构建配置](../tools/profiles/protected-v1.toml)和[目标核查](../tests/assurance/targets.py)限定 GNU Arm 14.3.1、Rust 1.90、Lean 4.19，开发固件 O0、关闭 LTO，核 CPU/FPU、库与命令摘要 | 缺预编译 core、compiler_builtins、libgcc 的完整构建来源、鉴定及独立编译重放。宿主 CLI 优化级别不能代表固件 |
| Q07 | 部分验证 | [清单](DEPENDENCIES.md)和[机器数据](dependencies.json)记录 63 个 Cargo、33 个 npm、1 个 WebView2、17 个 ESP 相关及 3 个分析工具条目，复核 120 份 Cargo 许可文件 | 依赖并集不同于单 ELF 实际链接集。仍需按发布制品确认许可相容性、可再分发范围、来源签名及通知文件 |

### 7. 复用范围与具体 MCU

| 编号 | 状态 | 要求和可复核结果 | 残余风险与关闭条件 |
|---|---|---|---|
| R01 | 已验证 | [分层账本](../tests/assurance/results/layers.json)区分 1 个公共、3 个 CPU、4 个 MCU、40 个板与驱动族候选范围，加 8 个集成实例。变化传播和拒绝规则经反例检查 | 56 个键只定义复核范围，不能证明 40 个驱动组合都可用。任一集成仍需核最终配置与机器码 |
| R02 | 部分验证 | F407VET6，Cortex-M4F。独立固件与仿真、[实板故障和进度](../tests/hardware/results/f407ve-lifecycle-delta.json) | 复核 512 KiB 容量、引脚、DMA 与片上时钟。不能直接套用 VG 容量与外设 |
| R03 | 部分验证 | G474RCT6，Cortex-M4F。[复测](../tests/hardware/results/g474rc-lifecycle-delta.json)确认隔离及生命周期 | 按 [RC 标称 256 KiB](https://www.st.com/en/microcontrollers-microprocessors/stm32g474rc.html) 验收。台架读数 512 KiB 仅记录，不阻塞、不扩容。当前编程限前 128 KiB。中断表、DMAMUX、FDCAN、定时器和时序需分别复核 |
| R04 | 部分验证 | H743ZIT6，Cortex-M7。[复测](../tests/hardware/results/h743zi-lifecycle-delta.json)和[通信](../tests/hardware/results/h743zi-access.json)不停核 | 重验总线域、D/I 缓存、屏障、DMA 可达区域和时钟。原持续观测曾中断，见 [独立复测](ENDURANCE.md) |
| R05 | 部分验证 | F103C8T6，Cortex-M3。[Standard 交叉构建与 CPU 仿真](../tests/assurance/results/targets.json)分别为 UART 工程和 CPU 探针，仿真 `RESULT 0 FAULTS 0` | 无本轮 F103 实板，UART、物理时序、异常、外设复位与容量仍需上板 |
| R06 | 不适用 | 当前 [F103 配置](F103.md)不开放 MPU 或 Protected | 保持拒绝，不继承 M4/M7 分区结论。若更换隔离机制或芯片即重新立项验证 |

### 8. 交付、责任和长期工作

| 编号 | 状态 | 要求和可复核结果 | 残余风险与关闭条件 |
|---|---|---|---|
| O01 | 部分验证 | [Safety Manual](SAFETY_MANUAL.md)、[贡献说明](../CONTRIBUTING.md)、[复现步骤](../tests/assurance/README.md)划分维护者、应用、集成、独立审查及社区职责 | 已有三份实测镜像的[本地打包与复核流程](../tests/assurance/README.md)，仍缺正式维护承诺、独立版本签署、受控长期二进制与台架归档。Git 摘要只能识别材料 |
| O02 | 未验证 | 仓库根许可尚未确定。[第三方许可](DEPENDENCIES.md)不能授予 SSRTOS 自有源码的使用权 | 权利人选择适合的许可证后再声明开源授权，核对历史贡献、示例和分发包。可参考 [GitHub 仓库许可说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository) |
| O03 | 未验证 | 已准备[长期门槛与数据校验](LONG_VERIFICATION.md)。本轮未运行 24 小时以上试验、大规模重复、环境或辐射试验 | 任务约束、合格环境、仪器、验收限值与审查人确定后执行。历史 [分段观察](SOAK.md)不能拼接为连续达标 |
| O04 | 不适用 | 本轮不申请汽车、民航、航天或工业认证。参考范围见[报告说明](#参考依据和采用程度)和[使用边界](SAFETY_MANUAL.md) | 未来若选定任务标准，应重新裁剪适用清单、分类、独立性与正式交付要求 |

## 处理次序

1. **先阻止错误部署。** 保持正式 Protected 拒绝。禁止混合信任项目使用平坦镜像。完成 P08、P09、B01、B03、B05 的设备静止、状态清理及独立停机设计评审后再连接实际执行器。
2. **再关闭时间和质量缺口。** 先测 T02、T03、T07，再按实际配置核对 T01、T04–T06、T08 的全部输入。优先拆分高复杂度特权路径并保留基线，补 Q02–Q06 的目标覆盖、工具来源和独立审查。
3. **按产品复用。** 针对选定任务、板卡与应用补 I03–I05、R02–R05 及 O01–O03。处理问题后给出新基线、影响范围、回归及失效清单，禁止修改历史记录以消除差异。
