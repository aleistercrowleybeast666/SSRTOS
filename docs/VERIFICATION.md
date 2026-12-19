# 验证与证据边界

## 可复现命令

在仓库根目录设置工具环境，再运行以下命令。构建器在 Protected 开发构建中直接运行 Lean 4.19.0，禁用信任导入的快捷路径并将警告视为错误。模型和按该工程生成的数值命题一起进入 Evidence.lean。生成器只插入整数和布尔量。lean.log 记录 Lean 输出，proof.json 记录每条定理的传递公理。独立验证器重读 hardware.toml、system.toml 和实际映像，无需重新构建。

```powershell
. .\scripts\env.ps1
cargo build --locked -p ss-cli -p ss-verify
Push-Location proof
lake build
Pop-Location
ss test tests/simulation/shell --protected-dev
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
|coherent、laneUpdate、enqueueBitmap、unlinkBitmap|同文件中的优先级队列与 u32 位图|已有一致性。列表和逐位函数抽象，未机械证明链表索引与实际位操作对应|
|firstPriority、dispatchSafe、cannotRunBlocked、cannotRunExhausted|select_allowed、kernel/src/time.rs 中 eligible|按优先级有序的候选队列，前一线程由运行时维护。阈值可保留符合资格的线程|
|successfulPushBounded、popBounded、ringIndex、boundedReservation|comm 和 dynamic 中有界队列与池|正常插入、取出及剩余量检查，不涵盖全部溢出策略|
|noDoubleAllocation、oldHandleCannotRelease|comm/src/transfer.rs 的分配和归还|单个槽位代数、无并发修改。动态对象的代数位宽需单独处理|
|endWithinRegion、disjointAccess、deviceScope、noForeignAuthority|core::Region、kernel::protection、driver|自然数模型，授权检查按单项权利建模。机器整数、MPU 和 DMA 假设另计|
|authorizedRoute、singleWriter、freshCommit、sequenceWrap|app/src/ports.rs、comm/src/transfer.rs|单写者受控复制。无跨核内存序证明，State 序号可回绕|
|timeInvariant、consumeExact、noEarlyRefill、replenishAtBoundary|kernel/src/time.rs 的 Account|已启用的正预算，按离散 tick 扣费|
|uniqueWindow、conditionalService|窗口掩码、tools/cli/src/analysis.rs|排序互斥、在给定需求和开销上界下的算术充分条件|
|stopNeedsCleanup、unsafeRecoveryBlocked、restartRequiresNewGeneration、boundedRetry|app::Life、arch/arm/apps.rs、arch/arm/mpu.rs|生命周期转移与重试上界，依赖实际清理、硬件停止和镜像恢复正确|

每个 Protected 工程附带分区对齐、栈、标识范围、时钟、授权、单输入单写者、路由契约、窗口及预算的**配置数值检查**。配置到整数的映射、最小供应算法和分析器本身仍在可信边界。报告中 conditional 仅适用于所列前提，unknown 必须按未证明处理。WCET、ISR、阻塞和内核开销若由工程提供，只验证数值约束，绝不据此把物理上界标为已证。调度测试、故障注入和时钟测量都不是机器码精化证明。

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
