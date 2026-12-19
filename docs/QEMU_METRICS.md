# Cortex-M4F 仿真路径统计

[基准工程](../examples/benchmark) 的普通镜像与仿真镜像分别接受 `ss verify` 复核。跟踪器还会在采集前后比对 ELF 与镜像报告，并检查固件给出的成功标记。
[两轮报告](../tests/performance/results/qemu/benchmark.md) 和[机器可读记录](../tests/performance/results/qemu/benchmark.json)标明当次 ELF、QEMU 版本、跟踪参数和符号地址。实板的周期测量见[硬件报告](PERFORMANCE_HARDWARE.md)。

## 复现

```powershell
. ./scripts/env.ps1
./target/debug/ss.exe build examples/benchmark
./target/debug/ss.exe test examples/benchmark
python tests/performance/qemu_bench.py
python tests/host/qemu_intervals.py target/acceptance/benchmark.json
python tests/performance/qemu_bench.py --shift 2 --repeat 1 --output target/acceptance/shift2
python tests/host/qemu_intervals.py target/acceptance/shift2/benchmark.json
```

## 一次唤醒可以包含多次调度

一次 `Wake` 从调用通知前的标记到高优先级等待者恢复。期间可能有 SysTick，并再次请求 PendSV。
在两轮 `icount shift=3` 的归档中，64 次唤醒内有 126 次 PendSV，其中 62 次唤醒跨越 SysTick。
同一镜像在 `shift=2` 的单轮对照中有 32 次唤醒和 32 次 PendSV。该差异取决于指令布局与仿真时钟。测试不要求某个固定的中断比例。

- `Wake` 包括期间所有切换。`Switch` 从最后一次 PendSV 入口开始，到同一个恢复标记结束。`Mpu` 取最后一次 PendSV 内的 MPU 编程区间，三项每次唤醒各一个样本，互相包含。
- 每个唤醒保存全部 PendSV 的起点、MPU 起止和对应 SysTick 序号。每轮另存 SysTick 的绝对记录序号。缺少配对、重复编程、前一段未完成和无中断的重复调度都会使此基准失败。
- 离线检查从位置重新计算三个区间与被打断次数，并按原始样本独立计算 14 组分位。另有四种正常时序、十三种不完整或乱序时序和七种报告损坏对照。

跟踪单位是每块至多一条目标指令的 TCG 记录。不能用板卡频率直接换算为微秒。完整逐指令日志仅在运行期间临时读取，归档保存标记、区间和样本，不含整份指令流。
