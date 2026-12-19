# Protected 与 Standard 的 MPU 路径

**本版只生成 PROTECTED_DEV_UNVERIFIED 开发镜像。** `ss build` 对正式 Protected 返回 SS403。只有显式指定 `--protected-dev` 才允许开发构建，固件和报告保留未验证标记。Standard 可独立启用 MPU，仍是 Standard。

每个应用有独立链接脚本、ELF、map、bin 与应用内 SVC 入口。Flash 和 RAM 容量为对齐的二次幂；Builder 从高地址分配，预留内核低地址和独立异常栈，输出 partitions.json。装配时以二进制节嵌入已链接应用。app_0 是 TOML 顺序第一个应用。没有跨应用 LTO，应用只能链接本镜像内的定义。每次切换设置三条 ARMv7-M MPU 映射。

|区域|用户访问|
|---|---|
|本应用 Flash|只读、可执行|
|本应用 RAM 与线程栈|读写、禁止执行|
|当前栈底 32 B|禁止，覆盖 RAM 映射|

内核和外设依赖特权默认映射。线程使用非特权 PSP，异常使用 MSP。切换保存 EXC_RETURN、通用寄存器和浮点扩展，恢复无浮点帧时清除浮点寄存器。系统调用从实际线程确定身份，检查对象、应用和输出指针。应用内线程彼此不隔离。MPU 不能检测应用区域内的任意 C 数组越界，也不能替代 DMA 控制器权限。

MemManage 等可归属的线程故障记录异常号、应用、线程、代数、tick、PC、SP、CFSR、有效的故障地址和 EXC_RETURN。栈不可靠时不解引用保存的 PC。保留最近 8 条，故障重启连续两次后再故障则停止。内核栈、不可归属或严重系统故障停机。不能重做已发生的外部副作用。

开发版本尚未建立预编译 Rust core、compiler_builtins 和 libgcc 的完整认证来源链。保留 section GC 的使用记录。O0 不能证明机器指令与源码一一对应。

## 时间保护

应用分区窗口在 frame_ticks 内循环，空隙运行 Idle。内部由固定优先级选择线程。线程与应用分别扣减预算，独立、固定相位补充，不累积结余。创建、重启和重新激活不触发额外补充。动态线程也计入所属应用总预算。period_ticks 表示下一次工作释放，deadline_ticks 用于报告未按期完成，quantum_ticks 是同级轮转时间片。应用在工作边界调用 ss_kernel_job_complete，等待下一次周期释放。一次普通 sleep 不代表工作完成。

Cortex-M 使用不可由非特权线程关停的 SysTick 和 PendSV。采用 tick 采样计费，在采样时把该段执行近似归入当时运行的线程及应用。短于一个 tick 的抢占、多次切换、异常和内核开销会导致偏差。Idle 抑制可选，最多等待最近的唤醒、释放、窗口、补充或 24 位计数器上限。此实现没有证明不可抢占区长度、丢 tick 情况、调度开销、额外运行量和物理截止时间。**不能以 tick 计费保证真实 CPU 时间上界。**

超限时已经保存 PSP。resume 在允许时使用保存的现场；restart_job 仅对显式 restart_safe 的静态入口重建栈，持有静态锁时扩大为应用停止；restart_app 走受控清理和重新初始化；stop_app 等待监督者。重启不回滚外部事务。应用重启风暴连续超过两次后转为停止。

timing.json 中的 gross_supply_ticks 按最差起始相位算出给定区间内的窗口供给。静态筛查只在同步、同主帧释放、独立周期、无自挂起、有可信的 WCET、阻塞、IRQ 及内核开销上限等假设成立时有意义。未提供必要参数时返回 unknown。条件充分性、最大占用限制和绝对截止期保证是三个不同结论。

## 构建限制与核查方法

使用 `tools/profiles/protected-v1.toml` 固定编译器、Lean、目标架构和预编译库摘要。构建器直接调用 rustc 编译固件代码，逐条检查 Rust 和 ARM GCC 的真实参数。遇到 CFLAGS、RUSTFLAGS、Cargo profile/target、额外链接器参数等覆盖时中止。C 应用先生成逐单元 .i 并检查宏展开后的优化相关标识，再编译这份输入。词法检查保守拒绝 optimize 同名标识，不保证能识别手写汇编和所有编译器扩展。预编译库的来源参数、外部工具完整性和实际执行时间都没有证明。当前开发配置支持 F407、G474RC/RE 和 H743ZI。F103 未开放 MPU 和 Protected。

|内核|Rust 的 CPU 参数|GCC 使用的硬浮点选项|
|---|---|---|
|Cortex-M4F|thumbv7em-none-eabihf 目标默认值|`-mcpu=cortex-m4 -mfpu=fpv4-sp-d16`|
|Cortex-M7|相同目标，显式 `-Ctarget-cpu=cortex-m7`|`-mcpu=cortex-m7 -mfpu=fpv5-d16`|

两行均要求 GCC 的 `-mthumb` 和 `-mfloat-abi=hard`。构建和重放时会按同一组参数查询并校验 libgcc 的独立摘要。错误或重复的 CPU/FPU 参数会使检查失败。Rust 的 core 与 compiler_builtins 共享相同的目标库。不得因此推断两个平台的编译结果、异常时序或浮点延迟相同。

运行 `python tests/host/guard_profiles.py --matrix` 可以复测[三个台架的隔离配置](../tests/hardware/README.md)，不访问调试器。该检查覆盖内存访问、设备调用、恢复、时间预算和开发镜像标记。G474 与 H743 设备用例只构建并复核实板固件，另行检查代理机返回 SS512。`--inspect` 只核对已有产物，不运行证明。

在 [增量示例](../examples/incremental/README.md) 中可复现单个头文件改动。需要审查输入假设、输出保证、调用栈、服务时间、共享资源、编译参数和最终映像。未经外部证实的应用契约不会提升状态。正式 Protected 的 build 和 verify 都返回 SS403。开发版需显式使用 --protected-dev。

## Cortex-M 异常返回检查

依据 [ST PM0214 异常入栈与返回](https://www.st.com/resource/en/programming_manual/DM00046982-.pdf#page=43)，开启 MPU 时，每个线程和 Idle 在内核私有上下文中另存一个 32 位 EXC_RETURN。只接受使用 PSP 回到线程模式的基本帧和浮点扩展帧。PendSV 用硬件给出的 LR 保存该值。恢复汇编从内核返回的寄存器对中取得栈地址和返回模式，跳过应用栈上的副本。

取出上下文前检查 8 字节对齐、栈底保护区、软件与硬件帧总长度、xPSR 填充位、等待返回位置以及栈中副本的一致性。对于应用还检查 Thumb 状态、线程模式和返回 PC 所在代码区。拒绝的候选记录软件故障 0x82，记录的软件栈指针指向保存区起点，不读取可疑 PC。停止或重建该应用后重新调度，每次分派最多处理三倍应用数的无效现场。Idle 检查失败或重试超过该界限时内核停机。

同应用的普通数据和一般寄存器内容仍由该应用负责。上述检查没有证明栈整体正确性、返回地址语义或恢复到硬实时截止点。若周期预算刚耗尽又遇到不可用的 PendSV 栈，保留已产生的计数，优先隔离该应用，不从过期的作业现场恢复。
