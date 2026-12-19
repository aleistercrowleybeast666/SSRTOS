# 处理器定时中断与分区调度验证

[运行器](run.py)把仓库中的 `ss_core`、`ss_kernel` 与实验入口链接为独立的裸机 ELF。在 QEMU 的一个处理器上运行。仅本地这组程序使用 ARM 半主机输出与退出，RISC-V 使用串口与仿真退出寄存器。不启动网络、SBI 或其他操作系统，不访问实板。不可把此 ELF 直接用于硬件。

```powershell
. .\scripts\env.ps1
rustup target add armv7r-none-eabi riscv32imac-unknown-none-elf riscv64imac-unknown-none-elf
python tests/architecture/run.py
python tests/architecture/run.py m4 m7 m0 m0plus m3 r52 rv64
python tests/performance/trace_report.py --check
```

M 系列用到 `thumbv6m-none-eabi`、`thumbv7m-none-eabi`、`thumbv7em-none-eabihf`、`thumbv8m.base-none-eabi`、`thumbv8m.main-none-eabihf`。见[16 项汇总](../../docs/SCHEDULER_TRACES.md)。要更新归档，运行 `python tests/architecture/run.py --output tests/performance/results/architecture-traces.json`，再运行 `python tests/performance/trace_report.py`。单个机型的调试结果应保留在默认目录。

要求 Lean 4.19.0、Python 3、ARM GNU 工具与 QEMU 10.0.2。默认保留 target/architecture 下的映像、日志和 probe.json。已归档的[结果](../performance/results/architecture-traces.json)记录编译目标、模型和摘要。ELF 含调试信息，其摘要可能与本地目录有关。

| 目标 | 处理器与平台 | 500 Hz 的来源 | 恢复检查 |
| --- | --- | --- | --- |
| m4、m7 | netduinoplus2 和 MPS2 AN500 | SysTick 异常 15，336000 / 50000 个计数 | R4–R11、LR、PC、xPSR、PSP、S0、S15、S16、S31 |
| m0、m0plus、m1、m3 | microbit M0 或 netduino2 M3 | 32000 / 240000 | 基础现场，M0+、M1 使用 M0 代理 |
| m23、m33、m35p | MPS2 AN505 M33 | 40000 | M23 用基础现场，其余另测标量浮点 |
| m52、m55、m85 | MPS3 AN547 M55 | 64000 | 基础与标量浮点，关闭 MVE |
| r5 | RealView EB 代理板，指定 Cortex-R5 | SP804，1 MHz，2000 次计数，GIC INTID 36 | System 模式上下文，R4、R8、R11、SP、LR 和程序计数器 |
| r52 | MPS3 AN536，Cortex-R52 | 物理通用定时器，62.5 MHz，125000 次计数，GICv3 INTID 30 | 同上，独立 IRQ 栈，按上一截止计数推进 |
| rv32 | virt，RV32IMAC 固件 | 10 MHz，20000 次计数，机器定时中断 7 | s0、s6、s11、SP、RA、mepc 与 mstatus |
| rv64 | virt，RV64IMAC 固件 | 同上，64 位计数与比较 | 同上，额外覆盖寄存器高位 |

R5 和 R52 使用 ARM 状态整数线程，依次读取 MIDR 部件号 0xC15 和 0xD13。R52 启动和寄存器访问按该架构，Rust 使用兼容的 Armv7-R 标量代码。对两个 ARM 映像做反汇编筛查，防止编译器为字节复制引入向量或浮点依赖。RISC-V 的双核实验移植与这里的程序共用 [M 模式陷入入口](../../arch/riscv/trap.S)，按字长选择 144 或 288 字节的整数帧。两种 RISC-V 模型均关闭 F、D、V 并读取 misa 复查。R 和 RISC-V 测试都没有启用硬浮点。所有架构均未在此测试中覆盖嵌套中断、跨核调度、板级驱动或者内存隔离。

M 系列从现有 SDK 的 [Thumb-1](../../arch/arm/entry_v6m.S) 或 [Thumb-2](../../arch/arm/entry.S) 入口复位。探针实现 Rust 回调，首次 SVC 恢复基础帧，SysTick 触发 PendSV。计数循环在 SP 与 8 字节边界相差 0 或 4 字节的两类现场之间交错，检查 xPSR 对齐位和 PSP 地址。使用真实 [Layout](../../arch/arm/frame.rs) 做帧范围与 PC 所属区域检查。要求 R4–R11 的值在每个时隙保持不变。支持浮点的场景由工作线程执行 VMOV，验证自动扩展栈帧和手动保存的高半部分。错误样本在第 18 次切换检查前改变 R8 或 S31 的标记。这里运行的是仿真探针，没有把该系统当作正式 Protected 固件。

## 为什么会有 384 个时限事件

[工作负载](probe.rs)由三个不主动让出、也不报告作业完成的线程组成。前四个 tick 给应用 A，后四个给 B。A 总预算 3，最高优先级线程预算 2。B 总预算 4。全部在主帧右端补充。分别在相对时限 2、3、8 检查内核记录的未完成作业。128 帧应产生 384 个事件，少一个或多一个都判失败。

| 已执行的槽位 | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 运行者 | A0 | A0 | A1 | Idle | B0 | B0 | B0 | B0 |
| 预算耗尽 | | 线程 0 | 应用 A | | | | | 应用 B |
| 事件字节 | 00 | 14 | 29 | 03 | 02 | 02 | 02 | CA |

每个事件字节的低两位是运行者，位 2 和 3 分别表示线程与应用耗尽，位 4 到 6 是时限事件掩码，位 7 表示本次有周期释放。只有全部三项在帧端释放才被接受。每次 IRQ 都核对实际运行者、寄存器、工作计数的唯一变化、窗口、预算、时限及下一次选择。系统时钟从 `0xfffffe00` 开始，1024 次中断后应为 512。

[Lean 契约](../../proof/SSPartition.lean)使用独立的预算扣减与选择函数。证明任意个完整主帧后恢复初始供给、跟踪序列周期性、每个运行者的计费总额与时钟回绕。测试先检查定理及传递公理，再取单帧输出逐字节匹配实际中断跟踪。额外构建故意改变一个保存寄存器的版本，必须在检查点被识别。

证明只对给定工作负载及数学模型成立。跟踪检查覆盖实际执行的 1024 步，未证明任意二进制路径。QEMU 指令计数用于可重复的虚拟时钟，不能据此估计实板延迟、WCET 或架构之间的速度差异。当前程序是 CPU 级测试，完整的应用构建移植范围见[移植说明](../../docs/PORTING.md)。

## 实现参考

SysTick 频率按 QEMU 10.0.2 的 [nRF51](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/nrf51_soc.c#L32)、[Netduino 2](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/netduino2.c#L32-L42)、[Netduino Plus 2](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/netduinoplus2.c#L32-L42)、[MPS2](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/mps2.c#L96-L106)、[AN505 和 AN547](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/mps2-tz.c#L1216-L1333) 设置。这些频率与 STM32 实板使用的内部时钟是独立参数。

R5 的 SP804 地址、中断和输入频率依据 QEMU 的 [RealView](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/realview.c#L193-L225) 和 [ARM timer](https://github.com/qemu/qemu/blob/v10.0.2/hw/timer/arm_timer.c#L364-L368)。R52 的 GIC 地址和物理定时器路由依据 [AN536](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/mps3r.c#L247-L302)，控制接口参考 [Arm GICv3](https://github.com/ARM-software/arm-trusted-firmware/blob/master/include/drivers/arm/gicv3.h)。RISC-V 外设地址参照 [virt](https://github.com/qemu/qemu/blob/v10.0.2/hw/riscv/virt.c#L80-L91)。
