# 架构相关的实时性检查

## 运行

从 SDK 根目录运行。编译机需要工程固定版本的 Lean 4。命令不会连接开发板。

```powershell
. .\scripts\env.ps1
cargo build --locked -p ss-cli
ss realtime examples/realtime --matrix --strict --require-latency
ss realtime examples/realtime --matrix --strict --require-latency --check --json
python tests/performance/architecture_report.py --check
python tests/host/target_timing.py
python tests/architecture/run.py
```

`--matrix` 保留工程原有的[时间证明](REALTIME.md)，额外以[架构场景](../proof/targets.toml)分析相同节拍率、静态线程的最小栈和各级预算。原配置的 WCET、阻塞、窗口和费用仍作为假设，不能自动从一种 CPU 迁移到另一种 CPU。场景表是 SDK 的测试输入，不是用户要维护的工程配置。普通运行与跨架构运行分别使用 `.ss/realtime` 和 `.ss/realtime-matrix`，均可通过 `ss clean` 清理。必须提供周期 Cortex-M 参考工程。若场景的计数周期、栈或延迟条件不足，跨架构运行会拒绝生成新报告，不会更改原工程的硬件类型。

[数值结果](ARCHITECTURE_TARGETS.md)记录的定时器、优先级位数、可选扩展和费用都是明确选定的参考参数。项目验证的目标仅为具体 TOML 中的原芯片。可用固件、仿真范围和实板状态另见[移植](PORTING.md)与[实板](../tests/hardware/README.md)。相同配置条件不会产生额外的独立实测。

[中断与调度轨迹](SCHEDULER_TRACES.md) 是另一组可复查的运行证据。M 系列在仿真机型的时钟下检查 SDK 异常汇编，R 系列和 RISC-V 通过各自的定时器驱动同一调度器。这些样本不改变上面的数值假设。

## 中断费用的来源

[SSArch.lean](../proof/SSArch.lean) 和 [matrix.rs](../tools/cli/src/matrix.rs) 用核心周期作为单位。对每个可能延迟内核的中断源给出单次成本 C、最短间隔 T、抖动 J 和额外积压次数 H。假设经抖动扩展后的候选到达序列满足最小间距，单次服务也有独立上界。每类中断在长度 x 内最多计入 H + ceil((x + J)/T) 次。`rtSpacedLast` 通过列表归纳限制最后一个到达，`rtSpacedCount` 证明上述个数界限，`rtInterferenceBound` 将各源的服务成本相加。

设 A 为十项成本中扣除 higher_irq_cycles 后的总量，W 为按各类到达数乘单次成本求和。递推从 A 开始，每步取 A + W(x)。若预留总量 L 不能覆盖 A + W(L)，工具拒绝这一场景。`rtLeastFixed` 证明存在可达的最小不动点，`rtIrqExact` 检查实际求得的迭代次数、代入结果以及所有满足上界判据的值都不小于报告值。求解器设置了最多 256 次迭代的资源限制。达到限制不能据此推断真实工作负载不可调度。

`RtResponse` 只接受符合前一轮到达约束的忙区间扩展，每轮实际非中断工作允许低于 A。`rtResponseSound` 将这个轨迹上界与从任意整周期采样相位到完成切换的纳秒界联系起来。所有中断和不可屏蔽源都须被覆盖，屏蔽、异常返回、抢占、恢复、缓存、写缓冲和总线争用都要另行建立上界。硬件系统能否由该递推描述仍是一项假设。

## Cortex-M

- SVC、SysTick 与 PendSV 按 [runtime.rs](../arch/arm/runtime.rs) 的 0x40、0x80、0xff 设置。按有效抢占优先级高位截断后，要求优先级依次降低，PendSV 不高于任何可编程优先级。四级实现取 1、2、3，使用四个抢占位时取 4、8、15。`rtMSound` 检查严格次序以及所有可配置字节编码。设定的分组必须与芯片和启动代码一致。见 [CMSIS NVIC](https://arm-software.github.io/CMSIS_6/v6.0.0/Core/group__NVIC__gr.html)。
- 使用 PRIMASK 屏蔽的单核入口。M0、M0+、M1 和 M23 场景使用两个优先级位，不依赖 BASEPRI。M3 采用整数帧，M4、M7 选用浮点路径。M33、M35P、M52、M55 和 M85 的场景选择单一安全域及浮点路径，未启用 MVE。型号间的可选特性见 [Arm 对照表](https://developer.arm.com/-/media/Arm%20Developer%20Community/PDF/Cortex-A%20R%20M%20datasheets/Arm%20Cortex-M%20Comparison%20Table_v3.pdf?hash=BF9752AB2044B1FDB7EAEF957A1D92F2943FA265&la=en&revision=a2b3e330-d417-49cc-8037-7f034a19197e#page=1)与 [M55 说明](https://developer.arm.com/-/media/Arm%20Developer%20Community/PDF/Processor%20Datasheets/Arm%20Cortex-M55%20Processor%20Datasheet.pdf?hash=974E13CB17F93528A2AC561E6A5DB4B1&revision=f05d3116-758d-4c13-aac1-0b2492ace41d#page=1)。
- [SSRTOS 帧布局](../arch/arm/frame.rs)按基本帧 32 + 36 字节、扩展帧 104 + 100 字节，加最多 4 字节对齐开销计算。从线程栈顶减已用字节及帧大小后，证明不会进入预留区，且还原加法与栈顶一致。要求已有独立论据来支撑线程最大栈用量、具体的帧布局和没有额外扩展压栈。32 字节预留量不表示每个配置都启用了 MPU。未验证 MSP、程序真实栈深、域间切换、懒保存或向量扩展。

## Cortex-R 与 RISC-V

R5 场景假设板级提供 32 位自增比较定时器，计数时钟由板级决定。例如 [AMD TTC](https://docs.amd.com/r/en-US/ug1085-zynq-ultrascale-trm/TTC-Counter-Features) 有 32 位计数及匹配中断。R52 使用 [Generic Timer 物理定时器接口](https://support.arm.com/documentation/100026/0101/generic-timer/generic-timer-functional-description)，参考条件只取低 56 位的无回绕区间。物理计数器、频率和路由由 SoC 提供。两类场景均检查 [GIC](https://arm-software.github.io/CMSIS_5/5.7.0/Core_A/html/group__GIC__functions.html) 的示例定时器优先级能通过优先级掩码，且优先于所声明的一组普通中断。仍须满足 IRQ 使能、运行级别、确认、清除、EOI 与屏障顺序，FIQ 及其他异常必须计入干扰。

RV32 和 RV64 使用独立的 mtime 与 mtimecmp。[RISC-V 特权规范](https://docs.riscv.org/reference/isa/priv/machine.html)允许比较结果反映到中断状态前存在延迟。`rtSpuriousIgnored` 证明较早到达的陈旧中断不应推进到期时间。`rtStableHighRead` 在计数值单调、两次高半字相等的前提下证明高低高读序列的组合结果。`rtSplitCompare` 对 RV32 先写全 1 低半字，再更新高半字，最后写入新低半字的序列证明两个中间值不会早于新旧值的较小者。该结论要求小端、按序可见的访问。RV64 场景假设对齐的 64 位访问。RV32 代码参见 [virt 端口](../platform/virt/board.rs)。这不覆盖 ESP32 的 TIMG 外设。

`rtCompareNoDrift` 对任意中断观察列表证明，以下一次比较值等于旧截止值加上周期的方式重装时，累计截止值只与有效推进次数有关。`rtCounterSound` 证明在从零起算的测试时域内，响应完成早于下次匹配且比较值不越界。模型要求边沿对齐、两域频率比例不变，延迟包括寄存器写入生效和中断状态传播。这里不处理独立硬件计数器回绕。另有 `rtWrapForward` 和 `rtWrapFuture` 证明[内核软件 tick 比较](../core/src/lib.rs)在距离严格小于 2³¹ 时的回绕算术。

## 可复查的边界

`SS428` 指定时器分频或频率不可表示。`SS429` 表示场景假设无效或无法满足。回归同时测试错误的中断周期、优先级位数、计数器有效位、频率整除、过长时域和不足的栈。各个证书都记录 Lean 版本、模型与输入摘要以及每条定理的传递公理。硬件、汇编与编译器没有被这些条件证明覆盖。架构场景只为移植提供条件分析。Protected 的工程验收按[当前矩阵](acceptance/MATRIX.md#b)核对，实际计时器频率和工作负载仍需复验。

## 用时

当前开发机以 `lean -t0 -DwarningAsError=true -j2` 分别检查两种文件，每种重新启动三个进程。SSArch 的 23 条通用定理中位数为 2.8537 秒，合入示例与 16 组场景的 203 条定理为 14.1491 秒。见[原始耗时](../tests/performance/results/lean-matrix.json)。这些数字不包含应用的交叉编译、镜像核对和仿真。
