# 验证与证据边界

从[当前矩阵](acceptance/MATRIX.md)、[工程报告](acceptance/ENGINEERING.md)和[复现方法](../tests/acceptance/README.md)开始。A 对应声明的功能。Protected 增加 B 中适用的保护要求。C、D 按已声明的性能和工程要求核对，E 由产品集成方承担。具体制品的验证结果和维护者的参考配置验收各自独立。

`python tests/acceptance/scope.py --assess Protected` 复核共同参考范围，声明附加能力时带 `--include`。`--check` 用于完整归档审查。严格物理时间界、完整处理器模型和 Lean 到机器码的证明见[研究附录](acceptance/MATRIX.md#research)。缺少严格研究结论不会使普通工程构建失败。Protected 的配置证明、编译策略、资源隔离和最终制品核验依然强制执行。明确承诺的时限、隔离和平台行为必须取得相应证据。

[早期功能和保护表](acceptance/README.md)以及 A26 的结论只覆盖当时的修订。用[双向追踪](acceptance/TRACEABILITY.md)核对变更对当前证据的影响。

## 怎样读检查结果

`ss build` 或 `ss test` 从工程选择运行模式。使用 `ss verify` 重放目标固件检查，使用 `ss verify --simulation` 重放仿真制品检查。命令加 `--json` 可取得 `data.verification`。新构建的 `report.json` 与 `report.md` 也保留各项结果。失败时退出码非零，JSON 顶层的 `verification` 标识本次操作的错误。只生成配置不会签发镜像结论。

|范围|适用判据|如何使用|
|---|---|---|
|artifact|配置、工具策略、独立 ELF 和固件内容检查、分区、增量影响、适用的 Lean 和仿真|顶层 status 只汇总本范围。任何必要项 FAIL 或 UNKNOWN 都不能发布本次构建结果|
|platform|具体 MCU、实板读回、计时边界和实验条件|按 ELF 和配置摘要关联硬件记录。构建本身不能观测实板|
|project|用户声明的供需模型、真实任务执行时间及系统干扰|分析值不替代任务验证。缺少实际 WCET 不阻止验证 OS 的权限与隔离|

PASS 对应已满足的具体判据，FAIL 表示不符合，UNKNOWN 表示缺必要证据，N/A 只用于不涉及此项的配置。各范围内部先判失败，再判未知，再判已满足。全部不适用才汇总为 N/A。版本成熟度由维护流程管理，独立于两种运行模式。


[A26 版本化审查](ASSURANCE_CASE.md)列出 13 个根模块、具名定理、Rust 和汇编、硬件前提及可复用范围。模型总数与按工程导入的定理数分开计算。复现见[保证检查](../tests/assurance/README.md)。

## 编译后任务路径

[SSJob 与三块板的样例](JOB_PATHS.md)对两个用户任务分别检查首次与恢复入口。按机器指令保守展开条件分支，检查每条路径到下一个完成或休眠请求的普通指令数及系统调用次数。对未知指令或无法收敛的循环拒绝给出上界。实际硬件时间、SVC 最坏成本和编译器语义保持仍是外部义务。

## 通信对象

[通信模型与证据对应关系](IPC_VERIFICATION.md) 列出了块的所有权、队列顺序、代数进位和长度前缀处理等性质。只有相应的对象类型出现在工程中才会加入对应的扩展模型。基础约束仍由配置证书和独立映像检查共同核对。

## 可复现命令

在仓库根目录设置工具环境，再运行以下命令。构建器在 Protected 构建中直接运行 Lean 4.19.0，禁用信任导入的快捷路径并将警告视为错误。模型和按该工程生成的数值命题一起进入 Evidence.lean。生成器只插入整数和布尔量。lean.log 记录 Lean 输出，proof.json 记录每条定理的传递公理。独立验证器重读 hardware.toml、system.toml 和实际映像，无需重新构建。

```powershell
. .\scripts\env.ps1
cargo build --locked -p ss-cli -p ss-verify
Push-Location proof
lake build
Pop-Location
ss test tests/simulation/shell
ss-verify tests/simulation/shell simulation
ss build examples/shell
ss-verify examples/shell build
python tests/host/image_check.py
```

## 证明覆盖

[SSProof.lean](../proof/SSProof.lean) 在 Lean 4.19.0 上通过 38 条抽象模型定理，逐条用 #print axioms 检查传递依赖。只允许 Lean 标准逻辑的 propext、Quot.sound 和 Classical.choice。拒绝未完证明、额外公理、native_decide 和缺少依赖报告的定理。生成的数值命题用内核归约检查。配置项多少影响定理数量。

|模型|对应实现|明确的前提或未覆盖项|
|---|---|---|
|step、readyOrigins、onlyReadyCanWait、removal|kernel/src/scheduler.rs 的 start/wait/wake/suspend/resume/remove|不证明调用方遵循锁和超时规则|
|coherent、laneUpdate、enqueueBitmap、unlinkBitmap|同文件中的优先级队列与 u32 位图|基础模型中的列表和逐位函数抽象。下行模型覆盖实际位运算|
|SSReady 的 rqPeel、rqAllLevels、rqDispatch、rqLinearCost 与 SS.cfgReadyCost|同文件 select_allowed、生成的 Evidence.lean|[32 位字、优先级/FIFO、资格、阈值和次数界](READY_QUEUE.md)。假定轮转后链表与位图一致、线程编号唯一且资格掩码正确。Rust 链表与模型的对应、周期和 WCET 未证明|
|firstPriority、dispatchSafe、cannotRunBlocked、cannotRunExhausted|select_allowed、kernel/src/time.rs 中 eligible|按优先级有序的候选队列，前一线程由运行时维护。阈值可保留符合资格的线程|
|successfulPushBounded、popBounded、ringIndex、boundedReservation|comm 和 dynamic 中有界队列与池|正常插入、取出及剩余量检查，不涵盖全部溢出策略|
|noDoubleAllocation、oldHandleCannotRelease|comm/src/transfer.rs 的分配和归还|单个槽位代数、无并发修改。动态对象的代数位宽需单独处理|
|endWithinRegion、disjointAccess、deviceScope、noForeignAuthority|core::Region、kernel::protection、driver|自然数模型，授权检查按单项权利建模。机器整数、MPU 和 DMA 假设另计|
|authorizedRoute、singleWriter、freshCommit、sequenceWrap|app/src/ports.rs、comm/src/transfer.rs|单写者受控复制。无跨核内存序证明，State 序号可回绕|
|timeInvariant、consumeExact、noEarlyRefill、replenishAtBoundary|kernel/src/time.rs 的 Account|已启用的正预算，按离散 tick 扣费|
|uniqueWindow、conditionalService|窗口掩码、tools/cli/src/analysis.rs|排序互斥、在给定需求和开销上界下的算术充分条件|
|stopNeedsCleanup、unsafeRecoveryBlocked、restartRequiresNewGeneration、boundedRetry|app::Life、arch/arm/apps.rs、arch/arm/mpu.rs|生命周期转移与重试上界，依赖实际清理、硬件停止和镜像恢复正确|

每个 Protected 工程附带分区对齐、栈、标识范围、时钟、授权、单输入单写者、路由契约、窗口及预算的**配置数值检查**。配置到整数的映射和分析器中未形式化的假设选择仍在可信边界。对不超过一帧的正时限，已由 [SSRealtime.lean](../proof/SSRealtime.lean) 独立验证每项窗口供应下界和一个达到该值的相位。16 条通用定理及工程生成命题的适用条件见[实时性验证](REALTIME.md)。报告中 conditional 仅适用于所列前提，unknown 必须按未证明处理。WCET、ISR、阻塞和内核开销若由工程提供，只验证数值约束，绝不据此把物理上界标为已证。调度测试、故障注入和时钟测量都不是机器码精化证明。

## 固件检查器

[ss-verify](../tools/verify) 独立于生成器解码 ELF32 小端 ARM 可执行文件、程序头、装载地址、可写和执行权限、向量表、MSP、ABI 指令序列和应用入口。检查固定分区的独立 ELF、BIN、重装符号、最终嵌入值与地址。按实际装载节重建 BIN，与 HEX 的有效字节集、校验和、入口、结束记录逐一对照。读取 .ss_config 与 .ss_tables 检查配置指纹、仿真标识、实际调度/授权/区域/设备/引脚/端口表。检查器共享配置解析库，不是独立认证工具。无法证明任意函数语义、所有控制流、特权配置的真实效果，不能排除恶意编译器或全套证据同时被替换。

image.json 的 programmed_bytes 包括数据初值，raw_bin_bytes 含空洞。RAM 统计包括实际分段、异常栈、私有分区预留与对齐损失的分项。compiler_layout 由目标端 size_of 生成，存入非装载的 .ss_sizes。应用和服务字段属于 Runtime 的子项，日志和队列等又属于 services 子项，不应重复相加。未独立划分的静态数据、栈真实峰值和已证上界可为 null。

## 工具和后续验证研究

[Charon](https://github.com/AeneasVerif/charon) 可从 Rust MIR 提取中间表示，[Aeneas](https://github.com/AeneasVerif/aeneas) 有 Lean 后端。适合先在纯函数 Region::contains、单槽分配和 Account 的子集尝试，对比抽象函数与生成定义，再逐步扩展到借用、数组索引和 panic 路径。需固定提取工具与 Rust 版本，审查库模型及终止性。当前没有完成 Aeneas 提取或精化证明，unsafe、异常栈、汇编、MMIO、并发和编译器不在这些定理覆盖内。

下表是未来工作项。所列来源用于范围研究。没有宣称符合标准、达到 SIL/ASIL/DAL 或取得工具鉴定。

|参考|工程差距|
|---|---|
|[IEC 61508-3](https://webstore.iec.ch/en/publication/5517)|安全生命周期、软件安全需求、支持工具评估、独立审核和现场故障数据|
|[ISO 26262-6](https://www.iso.org/standard/68388.html)|汽车软件安全需求分解、免受干扰论证、目标平台集成和结构覆盖|
|[FAA AC 20-115D 与 DO-178C](https://www.faa.gov/regulations_policies/advisory_circulars/index.cfm/go/document.information/documentID/1032046)|需求至代码和测试的双向追踪、适用等级覆盖、独立验证、DO-330 工具及 DO-333 形式化方法适用性|
|[FAA AC 20-170A 与 DO-297](https://www.faa.gov/regulations_policies/advisory_circulars/index.cfm/go/document.information/documentID/1046116)|平台、托管应用、集成角色分工，分区资源和变更影响的可复核证据|

## 增量实验与复查

在库根目录执行以下命令。示例在 system.toml 声明 Protected。

```powershell
ss build examples/incremental
ss report examples/incremental --json
ss impact examples/incremental --json
ss verify examples/incremental --json
python tests/host/incremental.py
```

构建器分别保留 .ss/build、.ss/simulation。查询仿真产物需带 --simulation。输出写入同卷临时目录，检查全部成功才发布。构建失败后，上一次成功产物仍在，但若输入已变，verify 和 report 将拒绝使用它。ss clean 仅清理带生成标志且路径未重定向的 SDK 输出。旧版输出不用于新构建。

* evidence.json 保存 SDK 与工程输入哈希、实际编译依赖、工具链和命令指纹、各应用与内核映像身份和逐文件校验表。.complete 是清单的 SHA-256。它用于发现意外损坏，没有签名和外部可信根。不能抵抗同时改写证据与摘要的攻击者。
* commands.json 记录进程参数，toolchain.json 含工具版本、编译环境覆盖变量名和 Protected 运行库身份。每个应用有编译器生成的 .d，Protected C 源另保留预处理后的 .i。图中以源文件和真实头文件为起点，检查主题、直连、反压、共用设备、监督和命令关系。
* impact.json 区分直接变更、依赖传播、需要全量检查的全局变更、映像变化和复查范围。缺失基线、命令和工具变化、SDK 或硬件变化、不可归属的输入及全局资源变化会扩大复查。构建前的 impact 只能预估，未检查尚未生成的产物。构建后的报告增加二进制对照。
* report.json 中 contracts 逐应用列出资源、接口、时效、故障策略和假设。contract_complete、hardware_verified 和 verified_protected 均为 false。当前执行完整重建与全部强制检查，未自动复用任何历史安全结论。verify 重读清单、工具与工程，重新解码装载数据，启用 Lean 时重新执行证明。
* 对 conditional 条目，Lean 按同帧同步释放假设检查每个作业的 WCET 与预算、一帧负载、同级和更高优先级干扰、阻塞、跨越帧数与 IRQ 和内核开销扣减。对不长于一帧的时限，Rust 分析器给出最小供给及相位，Lean 独立验证所有相位及达到下界的见证，主机测试再用小规模穷举交叉检查。周期 Cortex-M 项目校验 SysTick 计数。如有 `kernel.latency`，还会核对停止和分段执行判据。所有计算只对输入的假设值成立。参见[时间模型](REALTIME.md)和[实测对照](REALTIME_TARGETS.md)。

## 附加主机内存检查

PowerShell 中先载入 `. .\scripts\env.ps1`，再执行 `.\scripts\setup-memory.ps1` 和 `python scripts/check_memory.py`。可分别选择 `--c-only` 或 `--rust-only`。执行日志和成功摘要在 `target/acceptance`。默认工具目录是 D 盘的 Tools\Environment。用 `SS_TOOLS` 可改根目录。

日常复查可以运行 `python scripts/check_memory.py --quick`。C 检查不变。Rust 先按原生规模执行事件链逐轮对照、15 万步就绪队列状态机和 4,096 组调度对照，再在两个布局的 Miri 中跳过这三项。脚本要求三项名称均有原生通过记录，并检查每个布局实际过滤的项数。结果单列在 `target/acceptance/memory-quick.json`，`native_only` 列出仅用原生测试覆盖的项目。去掉 `--quick` 可让 Miri 按默认范围执行。

- [LLVM-MinGW UCRT x64 20261215](https://github.com/mstorsjo/llvm-mingw/releases/tag/20261215) 的 Clang 以 O1 打开地址与未定义行为检查。除纯 ABI 断言外，检查器还查看 PE 导入表中的 ASan、UBSan 调用。Shell 解析器使用 Shell 示例本次构建所生成的命令和文件表，用主机函数模拟 SVC。对每条有效命令分别测试容量 0 至完整响应长度加 2。输入包括 10 万条可复现的字节序列、无终止符的整行、整数上下限、时钟回绕和同一缓冲区收发。外部传感器样例穷举 16 位 SPI 帧，错误时要求保留调用者原值。
- [Miri](https://github.com/rust-lang/miri) 使用 nightly-2025-11-18、独立的 MIRI_SYSROOT 和目标目录，测试 x86_64 和 i686 两种 Linux 数据布局。解释运行时打开 strict provenance。为限制解释开销，调度状态机执行 1024 步，时间窗口与双核窗口各 160 帧，单生产者单消费者传输 512 组，16 个发送方各置位 32 次，工作队列轮转 512 次。普通主机压力测试仍按原规模执行。
- 解释器与主机插桩只覆盖执行到的路径。没有验证实际 MPU 配置、设备寄存器、DMA、异常入口汇编、所有并发交错或真实目标运行库。固件的发布工具链不依赖这些测试工具。

## Lean 运行成本

在当前 Windows 开发机上每项独立启动 Lean 4.19.0 三次，用两个作业并行。基础模型和先前 55 条定理的配置样例中位数为 [2.433 s 与 4.7693 s](../tests/performance/results/lean-before.json)。新增的全相位模型、时钟模型、F407 双任务时间证书（34 条）和 H743 完整构建证书（88 条）分别为 [3.6800、1.6108、5.4588 和 9.9737 s](../tests/performance/results/lean-realtime.json)。记录包括导入、可能热缓存以及同时进行的主机工作，不计应用编译、烧录或调试。配置不同、证明数量增长、工具版本变化都会影响结果。用 `python tests/performance/lean_timing.py 路径1 路径2` 对本地实际生成的源文件复测。开发时可在改配置后单独检查时间契约，完整构建、复核和批量回归仍须按对应模式执行。

### ARM 目标属性

[独立复核器](../tools/verify/src/attributes.rs)按 [Arm 构建属性规范](https://github.com/ARM-software/abi-aa/blob/main/addenda32/addenda32.rst) 解析当前 GNU 链接器输出的 aeabi 文件级属性，检查 M profile、架构版本、Thumb、浮点参数传递和指令集声明，拒绝未支持的 SIMD、MVE 以及不明确的嵌套或重复属性。检查非装载节能发现仅靠 BIN 对比无法发现的目标属性错误。属性可能无法区分同一指令集的不同 CPU，也不能代替逐条指令验证。额外限制和代理机型见[移植说明](PORTING.md)。

## Cortex-M 异常现场证书

启用 Lean 且具有独立 MPU 栈区的 ARM 工程会加入 [SSFrame.lean](../proof/SSFrame.lean) 中的 16 条模型定理和每个静态线程一条 `cfgMpuStack` 定理。`proof.json` 的 `mpu_stacks` 采用从 0 起算的应用编号和应用内线程编号，地址为半开区间。工具从实际构建的分区计算 `low` 和 `high`。复核器另外解码固件和应用的栈布局。重放时重新生成定理与报告，比较存档的公理集、`proof.json` 和 `report.json` 的 Lean 部分。

| 现场 | 软件入栈 | 硬件入栈 | 可选对齐 | 最大合计 |
|---|---:|---:|---:|---:|
| 整数 | 36 B | 32 B | 4 B | 72 B |
| 标量浮点 | 100 B | 104 B | 4 B | 208 B |

每个独立 MPU 线程预留 32 B 栈底保护区，按芯片采用的浮点 ABI 预留最大现场。因此应用可用上限为 `high − low − 32 − max_context_bytes`。示例的 2048 B 线程栈分配在 M4F、M7 上得到 1808 B。该计算没有包含异常处理使用的 MSP，不能证明任意调用路径均不会超过 1808 B。`user_stack_usage_proven` 保持为 false。

`ctxAreaExact` 关联下界的逐次减法和自然数区间。`ctxReadBeforePadding` 保证读取 xPSR 前有完整基础帧。`ctxBounds` 和 `ctxWord` 约束校验后的地址。`ctxProvisionSound` 证明在用户栈使用量不超过证书上限、PSP 对齐、帧类型与填充符合假设时区间可容纳该现场。`ctxTwoStacks` 在按字寻址的函数模型下证明保存一份合法现场，再写另一个不相交的栈，第一份现场仍可完整解码。

模型中的弱点是硬件异常入栈必须符合声明布局，保存和恢复顺序必须符合列表编码。未覆盖异常嵌套、惰性浮点、MVE、跨安全域返回、硬件勘误及编译器。另用[定时中断实验](SCHEDULER_TRACES.md)比对模型，执行真实 SDK 汇编、两种对齐和寄存器检查。它只覆盖给定样本。
