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

使用 `tools/profiles/protected-v1.toml` 固定编译器、Lean、目标架构和预编译库摘要。构建器直接调用 rustc 编译固件代码，逐条检查 Rust 和 ARM GCC 的真实参数。遇到 CFLAGS、RUSTFLAGS、Cargo profile/target、额外链接器参数等覆盖时中止。C 应用先生成逐单元 .i 并检查宏展开后的优化相关标识，再编译这份输入。词法检查保守拒绝 optimize 同名标识，不保证能识别手写汇编和所有编译器扩展。预编译库的来源参数、外部工具完整性和实际执行时间都没有证明。开发画像仅覆盖 F407。

在 [增量示例](../examples/incremental/README.md) 中可复现单个头文件改动。需要审查输入假设、输出保证、调用栈、服务时间、共享资源、编译参数和最终映像。未经外部证实的应用契约不会提升状态。正式 Protected 的 build 和 verify 都返回 SS403。开发版需显式使用 --protected-dev。
