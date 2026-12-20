# Standard 双线程实板响应

F407VE 和 G474RC 均使用标称 16 MHz HSI、1 kHz 周期节拍、体积优化和 LTO。两个线程各有 1,024 B 栈，优先级 2 和 9。关闭 MPU、动态对象、时间窗口和外设。每次启动采集连续 256 轮，要求每轮恰好前进两个 tick，通知值与轮次一致。任一异常会整组拒绝。两次编译使用相同[测量代码](../tests/hardware/stand/latency.c)，每个链接对应独立的 ELF 摘要及完整样本。

|芯片与版本|区间|最小 / 中位 / P99 / 最大周期|最大值 µs|最大周期变化|
|---|---|---:|---:|---:|
|[STM32F407VET6 基线](../tests/hardware/results/f407ve-latency-baseline.json)|普通节拍的工作中断间隔|368 / 369 / 369 / 369|23.062|—|
|[STM32F407VET6 基线](../tests/hardware/results/f407ve-latency-baseline.json)|到期唤醒|545 / 545 / 545 / 545|34.062|—|
|[STM32F407VET6 基线](../tests/hardware/results/f407ve-latency-baseline.json)|通知到恢复|666 / 666 / 666 / 666|41.625|—|
|[STM32F407VET6 调整后](../tests/hardware/results/f407ve-latency-cycles.json)|普通节拍的工作中断间隔|212 / 212 / 212 / 212|13.250|-42.5%|
|[STM32F407VET6 调整后](../tests/hardware/results/f407ve-latency-cycles.json)|到期唤醒|567 / 567 / 567 / 567|35.438|+4.0%|
|[STM32F407VET6 调整后](../tests/hardware/results/f407ve-latency-cycles.json)|通知到恢复|661 / 661 / 661 / 661|41.312|-0.8%|
|[STM32G474RCT6 基线](../tests/hardware/results/g474rc-latency-baseline.json)|普通节拍的工作中断间隔|383 / 396 / 396 / 396|24.750|—|
|[STM32G474RCT6 基线](../tests/hardware/results/g474rc-latency-baseline.json)|到期唤醒|599 / 599 / 599 / 599|37.438|—|
|[STM32G474RCT6 基线](../tests/hardware/results/g474rc-latency-baseline.json)|通知到恢复|735 / 735 / 735 / 735|45.938|—|
|[STM32G474RCT6 调整后](../tests/hardware/results/g474rc-latency-cycles.json)|普通节拍的工作中断间隔|231 / 235 / 235 / 235|14.688|-40.7%|
|[STM32G474RCT6 调整后](../tests/hardware/results/g474rc-latency-cycles.json)|到期唤醒|609 / 610 / 610 / 610|38.125|+1.8%|
|[STM32G474RCT6 调整后](../tests/hardware/results/g474rc-latency-cycles.json)|通知到恢复|720 / 720 / 720 / 720|45.000|-2.0%|

## 如何读这组数据

- 普通节拍的工作中断间隔取低优先级线程相邻读取 SysTick 当前值的最大间隔。从首次运行或通知返回开始，覆盖没有线程到期的第一个节拍，读到重装后半周期为止。包含循环和读寄存器的成本。
- 到期唤醒从第二个节拍的计数边界开始，到高优先级线程从 `ss_kernel_time_sleep(2)` 恢复，读取当前值为止。由周期减去当前值计算，包含计数重装相位，名义分辨率为一个时钟周期。
- 通知到恢复从低优先级线程在 `ss_comm_notify_send` 前取时开始，至高优先级线程从 `ss_comm_notify_wait` 返回后取时为止。包含写入时间戳、系统调用与切换，不包含低优先级线程之后的返回路径。
- 中位数取排序后第 128 与 129 项均值，P99 取第 254 项。调试器在采样完成后暂停读取报告，核对 ELF 加载段、时钟源和错误寄存器，然后恢复。频率按配置换算。没有外部时间基准，不能用这些最大值推导 WCET、物理中断延迟或其他负载上界。

早期 SSL1 只看刚好跨重装的相邻读数，个别样本仅 15 周期，可能在执行中断处理之前已看到重装。保留 [F407 原始试读](../tests/hardware/results/f407ve-latency-rollover.json) 和 [G474 原始试读](../tests/hardware/results/g474rc-latency-rollover.json)。上表仅使用修正后的 SSL2。

运行 `python tests/performance/latency_report.py --check` 可重算各组统计并检查样本、时钟和结果标志的反例。
