# 静态多核与核间通信

## 分核

`ss-amp` 是可选的 no_std 库。统一应用编号、统一线程编号、独立本地调度器。Partition 在构建时从应用所属 CPU 推导线程集合，核数和全系统应用、线程各自上限均为 32。一个应用只能有一个属主。禁止迁移、跨核抢占和跨核互斥锁。跨核控制应发送有界消息，由属主在本地执行。单核 STM32 构建没有 ss-amp 依赖。

每个 CPU 持有独立的 Local，内部是同一个 SSRTOS CoreState、硬件时间推进接口所需的剩余预算、发布与截止状态、局部计时器及通知。板级入口负责分配独立内核栈、设置异常入口和本地时钟源。未分配到本核的线程保持 Dormant，不得成为本地通知或计时器目标。启动时拒绝错配的 Job 表和包含其它核应用的时间窗口。不同核心的时间窗口可以重叠。模型中的两颗 CPU 可以按不同比率推进，不把一核的 tick 视为全局同步时钟。

## 共享内存协议

仅在目标支持 32 位原子操作时提供共享通道模块。要求参与者对共享区有一致的地址视图、字节序、自然对齐及原子操作支持。此实现要求硬件缓存一致或共享窗口在所有参与者上设置为非缓存共享内存，不允许同一物理页的可缓存别名。DMA 禁止访问共享控制字和已借用的块。屏障不能代替缓存维护。

|机制|发布与获取|容量及退化行为|
|---|---|---|
|Queue|单发送端、单接收端，头尾独立，单字消息|满返回 Full，空返回 Empty。不会覆盖尚未读取的数据|
|Pool|发送端按顺序填满所有字后提交，接收租约析构时归还整个块|1 到 32768 个块，块数为 2 的幂，每块 1 到 256 个 u32。未提交写入不可见|
|State|唯一发布者写入 u32，多读者读取最近一次发布的完整字|始终有初始值。快写慢读时允许丢失中间值|
|Signals|多写者按位或，接收者原子交换并清零|重复事件可合并。需要计数时用队列|

Queue 是每块一字的 Pool。游标以 32 位无符号数回绕，取模索引要求块数能整除 2³²。先写槽位再 Release 发布头，消费者 Acquire 获取头后读槽位，最后 Release 归还尾。生产者下一次重用槽位前 Acquire 观察尾。控制字各占一个 64 字节对齐的区域。以独占借用拆分句柄，禁止活跃读写端重置队列。遗失读租约可能使通道失去进展，不能通过绕过租约重用数据。重启需先让两个端点静止，握手确认代际并重新初始化，禁止单端擅自清空另一端仍可访问的内存。

Doorbell 在发布事件位后调用，平台必须保证普通内存写在设备中断请求前对对端可见。对端先应答中断，再读取位图，容许空中断。处理者应在本地预算内消费或延期处理。中断可以合并，必须以共享队列状态判空。跨核给本地线程的操作仍经 Local::notify 和普通调度器。

## 约束与证据

同构共享内存和异构 AMP 均需评估 CPU 频率偏差、内核态中断屏蔽时间、IPI 送达与合并、原子重试、SRAM 争用、缓存行和 DMA 突发干扰。控制器可能不支持跨总线的互斥访问。交换区无一致性或无跨核原子语义时拒绝部署此协议。H745/H747 的 HSEM、共享 RAM 时钟与 M7/M4 启动顺序须按实际硬件实现和验证。未为这些平台声明 WCET、Protected 或生产可用性。

```powershell
cargo test --locked -p ss-amp
cargo check --locked -p ss-amp --target thumbv7em-none-eabihf
cargo check --locked -p ss-amp --target riscv32imac-unknown-none-elf
```

主机测试覆盖 10 万个四字包、16 路并发通知、计数器回绕、租约保持、非本核访问、独立预算与 3 万 tick 的并行窗口。它们不能验证板上缓存一致性、总线干扰或中断延迟。

## 双核 RV32 仿真

```powershell
. .\scripts\env.ps1
ss test examples/amp
ss verify examples/amp --simulation
ss report examples/amp --simulation --json
ss port new D:\Work\two_harts --mcu QEMU_RV32_VIRT --level arch
ss port test D:\Work\two_harts
```

[双核示例](../examples/amp) 使用模拟机的两个 hart。机器模式启动，不加载 SBI 或其它操作系统。参考 [QEMU virt 平台](https://www.qemu.org/docs/master/system/riscv/virt.html)、[模拟机内存映射](https://github.com/qemu/qemu/blob/v10.0.2/hw/riscv/virt.c) 和 [RISC-V 机器态规范](https://docs.riscv.org/reference/isa/priv/machine.html)。代码及常量放在 0x80000000 起的模拟 RAM，数据区从 0x80100000 起。两个区各限 1 MiB。通用工具中的 flash_bytes 仅表示代码映像容量，cpu_hz 表示 CLINT 的 10 MHz 计时基准。模拟指令与真机周期没有已知对应关系。

启动时 hart 0 复制已初始化数据，清零 BSS，独占拆分端点并释放 hart 1。同步字位于 BSS 之后，依赖 virt 冷启动 RAM 初始为零。每个核心从同一线程配置推导自己的掩码、局部预算、计时与就绪状态，拥有 16 KiB 内核栈和 512 B 空闲栈。异常入口通过 mscratch 交换栈指针，保存整数寄存器、mepc、mstatus，关闭中断嵌套。CLINT 的 MTIMECMP 使用 RV32 分步写入，逐次补记遗漏的 tick。跨核通信使用固定的 SPSC 槽位，完成发布后对目标 hart 发 MSIP。处理端清请求、执行 I/O 屏障、提取合并位并唤醒等待者。多个消息共享一次中断时，读者取走消息后继续唤醒下一位等待者。

- 使用 Standard、静态线程、16 字节对齐且至少 512 B 的栈。cpu 只在应用表设置，应用内所有线程继承。每个 CPU 必须有应用。ARM 单核目标继续拒绝其它 CPU 编号。
- 该实验目标支持抢占、让出、睡眠、线程内同应用通知、时间片、CPU 预算和按核固定窗口。使用窗口时两核静态表的项数相同。窗口允许在不同核心并行。队列和 bytes4 缓冲通道仅支持跨核直连、单发送单接收、满时拒绝、容量为 1 到 256 的二次幂。读取的 tick 是发送者本地时间。传递时限、动态资源、同核 IPC 对象、引脚、库、服务、周期任务接口、执行隔离与 Protected 均未启用。
- 对外沿用 ss_kernel、ss_comm_notify 和 ss_app_port_write、read_try、wait。结构体出参必须位于当前线程活动栈内。跨应用直接线程通知会被拒绝。仿真专用诊断 ss_arch_cpu_id、ss_arch_ipi_count 和 ss_arch_simulation_end 供测试程序观察本核编号、中断数并结束测试。所有应用均在可信 M 模式执行，不能防止恶意应用直接修改内存。
- 只有 `ss test` 和 `ss port test` 运行此代理。模拟镜像包含配置摘要和实际线程表，`ss-verify examples/amp simulation` 独立检查 ELF、ABI、装载范围、入口、栈、线程绑定和 BIN/HEX。cpu.json 给出迁移策略、映射和未知干扰项。物理构建、烧录、调试和串口入口拒绝此机型。中断响应和总线时延上界保持未知，无无线栈。

用 `python tests/host/amp.py` 在包含空格的临时路径创建工程，执行 512 轮双向通信、两个低优先级寄存器探针、核间中断、权限拒绝、空队列等待超时、复核、重复镜像摘要、双核并行时间窗和线程表篡改检查。探针使用 Rust 内联汇编，检查常规与被调用者保存寄存器的活跃值。该测试在 virt 双核执行，真实器件、H7 异构处理器和 ESP32-S3 双核另需验证。
