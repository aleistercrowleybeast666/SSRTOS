# Standard 双线程实板响应

F407VE 和 G474RC 均使用标称 16 MHz HSI、1 kHz 周期节拍、体积优化和 LTO。两个线程各有 1,024 B 栈，优先级 2 和 9。关闭 MPU、动态对象、时间窗口和外设。每次启动采集连续 256 轮，要求每轮恰好前进两个 tick，通知值与轮次一致。任一异常会整组拒绝。两次编译使用相同[测量代码](../tests/hardware/stand/latency.c)，每个链接对应独立的 ELF 摘要及完整样本。

|芯片与版本|区间|最小 / 中位 / P99 / 最大周期|最大值 µs|最大周期变化|
|---|---|---:|---:|---:|
|[STM32F407VET6 基线](../tests/hardware/results/f407ve-latency-baseline.json)|普通节拍的工作中断间隔|368 / 369 / 369 / 369|23.062|—|
|[STM32F407VET6 基线](../tests/hardware/results/f407ve-latency-baseline.json)|到期唤醒|545 / 545 / 545 / 545|34.062|—|
|[STM32F407VET6 基线](../tests/hardware/results/f407ve-latency-baseline.json)|通知到恢复|666 / 666 / 666 / 666|41.625|—|
|[STM32F407VET6 调整后](../tests/hardware/results/f407ve-latency-cycles.json)|普通节拍的工作中断间隔|207 / 208 / 209 / 209|13.062|-43.4%|
|[STM32F407VET6 调整后](../tests/hardware/results/f407ve-latency-cycles.json)|到期唤醒|522 / 522 / 522 / 522|32.625|-4.2%|
|[STM32F407VET6 调整后](../tests/hardware/results/f407ve-latency-cycles.json)|通知到恢复|616 / 616 / 616 / 616|38.500|-7.5%|
|[STM32G474RCT6 基线](../tests/hardware/results/g474rc-latency-baseline.json)|普通节拍的工作中断间隔|383 / 396 / 396 / 396|24.750|—|
|[STM32G474RCT6 基线](../tests/hardware/results/g474rc-latency-baseline.json)|到期唤醒|599 / 599 / 599 / 599|37.438|—|
|[STM32G474RCT6 基线](../tests/hardware/results/g474rc-latency-baseline.json)|通知到恢复|735 / 735 / 735 / 735|45.938|—|
|[STM32G474RCT6 调整后](../tests/hardware/results/g474rc-latency-cycles.json)|普通节拍的工作中断间隔|222 / 224 / 224 / 224|14.000|-43.4%|
|[STM32G474RCT6 调整后](../tests/hardware/results/g474rc-latency-cycles.json)|到期唤醒|559 / 559 / 559 / 559|34.938|-6.7%|
|[STM32G474RCT6 调整后](../tests/hardware/results/g474rc-latency-cycles.json)|通知到恢复|677 / 677 / 677 / 677|42.312|-7.9%|

## 中间版本的各项最大周期

|版本|普通节拍间隔|到期唤醒|通知到恢复|
|---|---:|---:|---:|
|[STM32F407VET6 无事件直接返回](../tests/hardware/results/f407ve-latency-direct.json)|212|567|661|
|[STM32F407VET6 压缩线程状态与唤醒路径](../tests/hardware/results/f407ve-latency-tcb.json)|208|523|617|
|[STM32G474RCT6 无事件直接返回](../tests/hardware/results/g474rc-latency-direct.json)|235|610|720|
|[STM32G474RCT6 压缩线程状态与唤醒路径](../tests/hardware/results/g474rc-latency-tcb.json)|225|556|666|

第一步减少普通节拍的干扰，但两块板的到期唤醒都变慢。第二步将等待截止时间和永久阻塞标记分开存储，从等待队列直接移入就绪队列。最终版本还简化了单槽队列和启动栈填充。受代码布局等因素影响，各步骤收益不能相加。

## 同一负载启用精简异常栈

|芯片|Flash 变化 B|RAM 变化 B|低地址连续未变 B|变动后缀 B|
|---|---:|---:|---:|---:|
|[STM32F407VET6](../tests/hardware/results/f407ve-compact-cycles.json)|3664 → 3744|10712 → 8152|1432|104|
|[STM32G474RCT6](../tests/hardware/results/g474rc-compact-cycles.json)|3744 → 3824|10712 → 8152|1432|104|

此表另行开启精简模式，测量代码保留 4,120 B 采样区和两份 1,024 B 应用栈。启动前填充 1,536 B 异常栈。只保存 384 位差异位图，不归档实际栈数据。变动后缀从首次观察到变化的低地址计算至栈顶。未写入的保留空间、恰巧相同的字和未出现的嵌套异常会使结果低估峰值。栈底标记只在启动与节拍检查，不能替代硬件隔离。

## 如何读这组数据

- 普通节拍的工作中断间隔取低优先级线程相邻读取 SysTick 当前值的最大间隔。从首次运行或通知返回开始，覆盖没有线程到期的第一个节拍，读到重装后半周期为止。包含循环和读寄存器的成本。
- 到期唤醒从第二个节拍的计数边界开始，到高优先级线程从 `ss_kernel_time_sleep(2)` 恢复，读取当前值为止。由周期减去当前值计算，包含计数重装相位，名义分辨率为一个时钟周期。
- 通知到恢复从低优先级线程在 `ss_comm_notify_send` 前取时开始，至高优先级线程从 `ss_comm_notify_wait` 返回后取时为止。包含写入时间戳、系统调用与切换，不包含低优先级线程之后的返回路径。
- 中位数取排序后第 128 与 129 项均值，P99 取第 254 项。调试器在采样完成后暂停读取报告，核对 ELF 加载段、时钟源和错误寄存器，然后恢复。频率按配置换算。没有外部时间基准，不能用这些最大值推导 WCET、物理中断延迟或其他负载上界。

早期 SSL1 只看刚好跨重装的相邻读数，个别样本仅 15 周期，可能在执行中断处理之前已看到重装。保留 [F407 原始试读](../tests/hardware/results/f407ve-latency-rollover.json) 和 [G474 原始试读](../tests/hardware/results/g474rc-latency-rollover.json)。上表仅使用修正后的 SSL2。

运行 `python tests/performance/latency_report.py --check` 可重算各组统计并检查样本、时钟和结果标志的反例。
