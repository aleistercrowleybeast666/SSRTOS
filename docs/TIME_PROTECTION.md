# Protected 时间保护

## 生效范围

真实 F407、G474、H743 的 Protected 制品使用静态 HSI 时钟和独占的 32 位 TIM5 CH1。计数单位是一次定时器递增。在规定的无分频时钟树下它等于一个标称内核周期。比较输出不接引脚，不发 DMA 请求。检查器核对 ELF 的外部 IRQ 50 指向专用处理程序，拒绝冲突和 tickless。运行时启动自检比较标志、计数推进、中断使能与优先级读回，在周期中断中检查时钟树。

Standard 不占用该硬件。开启预算后仍按 tick 采样。QEMU 的 Protected 测试覆盖调度与异常逻辑，使用采样替身。查看 `.ss/build/image.json` 或 `.ss/simulation/image.json` 的 `time_enforcement`。硬件状态初值 UNKNOWN，代理硬件比较为 N/A。缺少 MPU、预算比较端口或适配的异常入口时不接受物理 Protected。

## 区间如何计费

- `arch/arm/quota.rs` 在选定线程、更新 MPU 和返回槽后读起点，按线程和应用可用计数的较小者设置比较值。若编程期间已到期，写 NVIC 挂起位补发。
- 结算时先读终点，再撤销比较。PendSV、SysTick、比较中断或故障路径中最先取走区间的入口负责结算，其余入口不重复扣费。退出、阻塞或作业完成不能撤销先前运行的区间。Idle 没有区间。
- 区间包含恢复尾部、用户指令、系统调用、被打断时的中断开销，直到首次结算采样。扣给原线程及所属应用。调度判断、重建现场、更新 MPU 等处于结算与下次发放之间的工作是系统开销，降低可用 CPU 供应。窗口或补充到达时先结算再推进日历，迟到部分保守记入上个区间。故障与超限相遇时保留计费，故障隔离优先。
- `kernel/src/meter.rs` 为每个线程、应用分别保存余数，不因频繁切换截断。预算用尽触发调度，待 PendSV 保存现场后执行策略。重新激活不会额外给预算。每个账户仅在自身补充边界清空余数。
- `kernel/src/wall.rs` 从启动 SysTick 之前的参考点计算到期周期，按固定步长移动参考点。一次最多补处理四个周期，逐个跨越窗口和补充边界。已经被前次合并处理的挂起通知可以有一次零步。两次连续不推进、滞后超过四个周期、时钟源异常或无效计数差时进入内核错误处理。不得把这个错误路径当成应用恢复。
- 计数差按模 2³² 取值，有效观测间隔不超过 2³¹−1。丢失整圈无法从两个样本识别。普通 WFI 要求两个时基继续计时。禁止动态变频、深睡、第三方改写定时器和屏蔽中断的特权扩展。调试暂停期不计入实时实验。

## 可以声称的界限

设账户一个补充周期的额度为 T 个计数。每次运行先取不超过剩余的授权 g。若计时区间覆盖全部用户执行、各区间串行、不漏结算、耗尽后不能重新调度、补充只发生在指定边界，并且硬件到期至结算的间隔至多 Δ，则该周期内计费和至多 T + Δ。只有最后一个区间可能超出该账户的额度。线程和应用分别应用此结论。它描述预算上限，不能推出任务一定在限时内完成，也不能直接推出任意滑动时间段内的供给。

Δ 的实物论证需独立约束时钟误差、比较传播和异常入栈、PRIMASK 段余量、高优先级干扰及到结算读数前的执行。若目标是到下一个应用开始运行，还须加上撤销、策略、清理、PendSV 选择、MPU 切换和出栈。总线争用、缓存状态、Flash 等待、浮点帧和可配置对象数会改变时长。要求部署前验证配置和工作负载下窗口可用供应。当前无通用数值 Δ 或 WCET 证明。

## 诊断与复核

`ss_kernel_thread_meter` 或 Rust `meter()` 只读自身及所属应用已结算的计数。高低字合并得到 64 位累计值。partial 是本补充周期已扣但不足一个 tick 的部分，intervals 为结算次数。峰值和统计自引导累计，并不随应用重启清零。peak_excess 是已观测的超出该账户授权的最大计数。app_peak_svc 从 Rust SVC 入口到写结果之后采样，不含汇编序言、尾声及后续 PendSV。app_budget_irqs 是本应用持有区间时处理比较中断的次数。统计量不能当作完整路径上界。

```powershell
cargo test --locked -p ss-kernel --lib time::
cargo test --locked -p ss-stm32 --lib budget::
python tests/host/budget_timer.py --elf
```

寄存器与中断表按 ST 的 [F407](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/master/Include/stm32f407xx.h)、[G474](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-g4/master/Include/stm32g474xx.h)、[H743](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-h7/master/Include/stm32h743xx.h) 核对。不同料号和修订需要复核参考手册、勘误及实际板级时钟。
