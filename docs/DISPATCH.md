# 从完整固件复核时间分区

[示例工程](../examples/partition) 用普通应用、真实的 MPU 切换和固件 SysTick 路径运行。它与[裸机架构轨迹](SCHEDULER_TRACES.md)使用同一份 [Lean 分区模型](../proof/SSPartition.lean)。这个例子只有故意不完成工作的线程，用来产生可预测的超期和预算耗尽。

## 一帧如何运行

每秒 500 个节拍，两个应用都在每帧开始时补充预算。表中行号为刚结束的节拍，第一次运行发生在第 1 行之前。

|节拍|运行并计费|耗尽|本次超期|随后分派|
|---:|---|---|---|---|
|1|High_Run|无|无|High_Run|
|2|High_Run|线程|High_Run|Low_Run|
|3|Low_Run|第一个应用|Low_Run|Idle|
|4|Idle，未计费|无|无|Other_Run|
|5–7|Other_Run|无|无|Other_Run|
|8|Other_Run|第二个应用|Other_Run|High_Run|

第 8 行同时释放三个新作业。对 128 帧，三个线程分别计费 256、128 和 512 次，128 次空闲。应有 512 次切换、384 次超期和 384 个发生耗尽的节拍。若线程和应用在同一节拍用完预算，两位标记同时置位，耗尽节拍只计一次。

## 能证明哪些性质

[SSDispatch.lean](../proof/SSDispatch.lean) 在三线程、一个空闲编码的约束下证明事件码唯一性和可逆性。`dispatchEvidence` 说明，合法投影逐字节等于参考序列时可还原整个逻辑事件序列。`dispatchQuotas`、`dispatchCounts` 和 `dispatchCounts1024` 进一步给出任意整帧的计费、超期及补充次数。`dispatchDelta` 只在间隔小于 2³² 个计数时证明一次无符号求差正确。`dispatchLastByte` 检查最后一个记录区间。

证明输入是数学结构。Python 另行核对每个原始时间戳的格式、线程号、被计费者、下一次选择、两类耗尽、截止期掩码和释放掩码，再与 Lean 求值结果比较。完整解码器、汇编、故障归属、编译器、定时器和 DWT 的实现精化尚未证明。

提供两种重复实验的方式。前者从已归档的原始记录重算，后者重建三个目标及其模拟镜像。两者都会运行 Lean，不会连接实板。

```powershell
python tests/host/partition_trace.py --check
python tests/host/partition_trace.py --matrix
```

在仿真中，SSP1 的周期计数器状态固定为 4，读数为零。Rust 复核器在报告生成和 `ss verify --simulation` 时分别检查 [schedule.bin](../tools/verify/src/schedule.rs)。更改摘要和报告内容仍需通过对原始数据的独立解码。配置定理的计数与实验模型的 26 条定理分列。

## 记录格式和测量范围

`[kernel].schedule_trace = true` 仅用于 Standard F407、G474、H743，要求 MPU、固定节拍、正数主帧、主 SRAM、关闭数据缓存和 `cycle_trace`。记录区由内核持有，应用无权访问。关闭后不保留采样符号。实板和仿真均为 28,704 B。F407VE 本示例用相同构建选项进行开关对照，启用后增加 616 B Flash 和 28,704 B RAM。具体固件可能不同。

记录按小端排列。32 B 头部依次是 SSP1、版本 1、计数器状态、标称频率、每节拍周期数、线程槽位数、提交行数、写入状态，各占 4 B。计数器状态 1 表示启动、2 表示不可用、3 表示停滞、4 表示仿真。写入状态 0 表示无未提交行，1 表示最后一行等待分派，2 表示下次 SysTick 先于 PendSV 到来，整个记录拒绝。记录满后停止更新。只读每次分派后提交的前缀。

|每行偏移|长度|内容|
|---:|---:|---|
|0|4|本次节拍号，从 1 开始|
|4–6|各 1|被打断的线程、被计费的线程、随后分派的线程。255 表示空闲或未计费|
|7|1|位 0 为线程耗尽，位 1 为应用耗尽|
|8、12|各 4|截止期事件和新作业释放的线程位图|
|16、20|各 4|SysTick 入口及随后分派完成前的 DWT CYCCNT|
|24|4|SysTick 入口采样的当前值，低 24 位|

记录只覆盖 SysTick 和之后第一次 PendSV 的决定。其他主动让出或系统调用切换不会额外生成一条。入口到分派的周期差不包含异常入栈、最后的寄存器恢复和硬件返回。SysTick 相位只能模一个周期解释。空闲时 WFI 可能影响 DWT。采样本身也会增加开销。这些观察不能证明物理 WCET、外部时钟、无漏节拍或真实停止延迟。

## 有线台架

```powershell
python tests/hardware/prepare.py f407ve partition
ss build target/boards/f407ve-partition
ss verify target/boards/f407ve-partition
ss cycles target/boards/f407ve-partition --adapter cmsis-dap
```

上面的最后一条只做预演。按[台架流程](../tests/hardware/README.md)核对芯片、供电、负载和调试器后才能执行。真实采集会短暂停核后恢复，先确认已启动的固件有足够时间填满 1024 个节拍。工具复核板上程序与指定 ELF 的所有可烧写段、调试器、时钟选择、SysTick 重载值和 CFSR。只对专用 `bench_partition` 启用固定轨迹判据，普通用户工程只提供观测摘要。

## 实板 SSP1 记录

每板按相同的 500 Hz 分区配置记录 1,024 tick。逐条重放确认有 512 次切换，故意制造的耗尽与截止期事件各 384 次。以调试器短暂停核读出填满的缓冲区，比较各 Flash 段，离线从头部和原始行重新计算统计量。用 `python tests/host/bench.py` 可复核。

| 记录 | SysTick 入口至分派最大周期 | 标称频率 | 换算 µs |
|---|---:|---:|---:|
| [F407VE](../tests/hardware/results/f407ve-partition-cycles.json) | 2674 | 16 MHz | 167.125 |
| [G474RC](../tests/hardware/results/g474rc-partition-cycles.json) | 2904 | 16 MHz | 181.500 |
| [H743ZI](../tests/hardware/results/h743zi-partition-cycles.json) | 6737 | 64 MHz | 105.266 |

这些数字仅为该工作负载、该采样范围内的最大值，未包含进入异常前的等待和退出后的恢复。不可代入另一测试的[停止时延假设](REALTIME_TARGETS.md)。
