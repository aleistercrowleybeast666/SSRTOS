# SSRTOS V0.1 测试报告

> 历史试验汇总。当前三板数据见[修订与制品对照](acceptance/BOARD_CHANGES.md)和[已知边界](KNOWN_ISSUES.md)。

截至 2026-12-20T11:38:49Z，三块实板归档 145 份观测记录，对应 101 个不同的固件 ELF。一个固件可有多次观测。各行链接到原始结果，保留芯片型号、烧录镜像摘要、时钟和观测方式，移除了探针序号。新增代码在独立复核或重新上板前不继承旧镜像的结论。

## 实板与验收口径

使用 DAPLink / CMSIS-DAP，经 SWD 检查内核、芯片系列与容量，型号和封装由板主确认。加载后校验 Flash，在采集时重新比对 ELF 段。每项只要求本用例的预期结果。进度类单元格列出两次有效快照之间的增量，观测间隔各异，不能直接作为吞吐量比较。各用例独立计时。调试器在 H743 读取块池、事件和内存用例时曾出现暂停超时，成功记录来自复查。H743 内存用例的旧读取器在不停核时未输出暂停标志。详见[采样限制](PROTECTED.md)。

| 项目 | STM32F407VET6 | STM32G474RCT6 | STM32H743ZIT6 |
|---|---|---|---|
| 启动与休眠 | [+90 轮](../tests/hardware/results/f407ve-boot.json) | [+204 轮](../tests/hardware/results/g474rc-boot.json) | [+87 轮](../tests/hardware/results/h743zi-boot.json) |
| 浮点抢占、同步与 IPC | [+387 轮](../tests/hardware/results/f407ve-core.json) | [+379 轮](../tests/hardware/results/g474rc-core.json) | [+514 轮](../tests/hardware/results/h743zi-core.json) |
| 双周期任务 | [+30 轮](../tests/hardware/results/f407ve-realtime.json) | [+30 轮](../tests/hardware/results/g474rc-realtime.json) | [+30 轮](../tests/hardware/results/h743zi-realtime.json) |
| 消息、流与等待集 | [+2,408 轮](../tests/hardware/results/f407ve-frames.json) | [+2,394 轮](../tests/hardware/results/g474rc-frames.json) | [+2,396 轮](../tests/hardware/results/h743zi-frames.json) |
| 块池交接 | [1,803 次归还](../tests/hardware/results/f407ve-blocks.json) | [1,797 次归还](../tests/hardware/results/g474rc-blocks.json) | [5,055 次归还](../tests/hardware/results/h743zi-blocks.json) |
| 级联事件与多源聚合 | [4,802 次投递](../tests/hardware/results/f407ve-events.json) | [4,784 次投递](../tests/hardware/results/g474rc-events.json) | [5,472 次投递](../tests/hardware/results/h743zi-events.json) |
| Shell、工作队列、日志、追踪、参数、文件、看门狗恢复 | [49 次命令，恢复后 +202 轮](../tests/hardware/results/f407ve-services.json) | [49 次命令，恢复后 +201 轮](../tests/hardware/results/g474rc-services.json) | 未归档 |
| IPv4/UDP 内存回环与 FAT16 内存盘 | [+320 条，10,240 B 追加与重读](../tests/hardware/results/f407ve-telemetry.json) | [+360 条，11,520 B 追加与重读](../tests/hardware/results/g474rc-telemetry.json) | 未归档 |
| SSU1 分块接收与签名校验 | [接受版本 4，+13 次心跳](../tests/hardware/results/f407ve-firmware_check.json) | [接受版本 4，+12 次心跳](../tests/hardware/results/g474rc-firmware_check.json) | 未归档 |
| 1 kHz 双应用模拟闭环 | [32 轮，64 次完成](../tests/hardware/results/f407ve-control_loop-cycles.json) | [32 轮，64 次完成](../tests/hardware/results/g474rc-control_loop-cycles.json) | 未归档 |
| 后台验签时的 250 Hz 控制调度 | [256 次释放，0 次超期](../tests/hardware/results/f407ve-service_load-cycles.json) | [256 次释放，0 次超期](../tests/hardware/results/g474rc-service_load-cycles.json) | 未归档 |
| 片内参考电压 | [3,360 次转换](../tests/hardware/results/f407ve-adc.json) | [3,200 次转换](../tests/hardware/results/g474rc-adc.json) | [3,200 次转换](../tests/hardware/results/h743zi-adc.json) |
| 内部 PWM 和权限 | [+240 轮](../tests/hardware/results/f407ve-timer.json) | [+239 轮](../tests/hardware/results/g474rc-timer.json) | [+240 轮](../tests/hardware/results/h743zi-timer.json) |
| DMA 超时后完成 | [+212 轮](../tests/hardware/results/f407ve-dma-live.json) | [+212 轮](../tests/hardware/results/g474rc-dma-live.json) | [+210 轮](../tests/hardware/results/h743zi-dma-live.json) |
| 时间分区 SSP1 | [1,024 tick，512 次切换](../tests/hardware/results/f407ve-partition-cycles.json) | [1,024 tick，512 次切换](../tests/hardware/results/g474rc-partition-cycles.json) | [1,024 tick，512 次切换](../tests/hardware/results/h743zi-partition-cycles.json) |
| 运行快照 SSD1 | [4 线程，4 条记录](../tests/hardware/results/f407ve-observer-inspect.json) | [4 线程，4 条记录](../tests/hardware/results/g474rc-observer-inspect.json) | [4 线程，4 条记录](../tests/hardware/results/h743zi-observer-inspect.json) |
| 内核周期基准 SSC1 | [14 × 32 个样本](../tests/hardware/results/f407ve-benchmark-cycles.json) | [14 × 32 个样本](../tests/hardware/results/g474rc-benchmark-cycles.json) | [14 × 32 个样本](../tests/hardware/results/h743zi-benchmark-cycles.json) |
| 周期任务 SSJ1 | [64 次完成](../tests/hardware/results/f407ve-jobs-cycles.json) | [64 次完成](../tests/hardware/results/g474rc-jobs-cycles.json) | [64 次完成](../tests/hardware/results/h743zi-jobs-cycles.json) |
| 收尾休眠检查 | [+480 轮](../tests/hardware/results/f407ve-boot-quiet.json) | [+477 轮](../tests/hardware/results/g474rc-boot-quiet.json) | [+478 轮](../tests/hardware/results/h743zi-boot-quiet.json) |

[1 kHz 闭环测量](CONTROL_LOOP.md)比较端口写入引起的再次分派。[双线程实时响应](LATENCY.md)记录普通节拍间隔、睡眠到期唤醒和通知恢复的跨线程耗时。内核区间的原始周期和按标称频率换算的最大值见 [DWT 基准](PERFORMANCE_HARDWARE.md)。周期任务的指令路径、额外开销与实测值见[路径检查](JOB_PATHS.md)、[采样范围](JOB_TRACE.md)和[任务测量](JOB_MEASUREMENTS.md)。样本最大值不能证明 WCET。ADC 未连接标准源，TIM 只验证内部比较，DMA 使用内部测试模式。

## 隔离与恢复

| 项目 | STM32F407VET6 | STM32G474RCT6 | STM32H743ZIT6 |
|---|---|---|---|
| 内存与栈 | [4 条事件，监督 +3 轮](../tests/hardware/results/f407ve-memory.json) | [4 条事件，监督 +3 轮](../tests/hardware/results/g474rc-memory.json) | [4 条事件，监督 +5 轮](../tests/hardware/results/h743zi-memory.json) |
| 设备访问 | [1 条事件，监督 +5 轮](../tests/hardware/results/f407ve-device.json) | [1 条事件，监督 +7 轮](../tests/hardware/results/g474rc-device.json) | [1 条事件，监督 +9 轮](../tests/hardware/results/h743zi-device.json) |
| 应用恢复 | [3 条事件，监督 +6 轮](../tests/hardware/results/f407ve-recovery.json) | [3 条事件，监督 +6 轮](../tests/hardware/results/g474rc-recovery.json) | [3 条事件，监督 +10 轮](../tests/hardware/results/h743zi-recovery.json) |
| 预算超限 | [5 条事件，监督 +3 轮](../tests/hardware/results/f407ve-timing.json) | [5 条事件，监督 +4 轮](../tests/hardware/results/g474rc-timing.json) | [5 条事件，监督 +6 轮](../tests/hardware/results/h743zi-timing.json) |
| 跨应用通信与故障后进度 | [拒绝 36 项次，停止后 510 轮](../tests/hardware/results/f407ve-access.json) | [拒绝 36 项次，停止后 213 轮](../tests/hardware/results/g474rc-access.json) | [拒绝 36 项次，停止后 232 轮](../tests/hardware/results/h743zi-access.json) |
| 暂停恢复、故障停机、重启及清理 | [暂停 2 帧，清理 3 次，第 4 代 +36 轮](../tests/hardware/results/f407ve-lifecycle.json) | [暂停 2 帧，清理 3 次，第 4 代 +36 轮](../tests/hardware/results/g474rc-lifecycle.json) | [暂停 2 帧，清理 3 次，第 4 代 +37 轮](../tests/hardware/results/h743zi-lifecycle.json) |
| 公共代码调整后的生命周期复测 | [暂停 2 帧，清理 3 次，第 4 代 +36 轮](../tests/hardware/results/f407ve-lifecycle-delta.json) | [暂停 2 帧，清理 3 次，第 4 代 +36 轮](../tests/hardware/results/g474rc-lifecycle-delta.json) | [暂停 2 帧，清理 3 次，第 4 代 +37 轮](../tests/hardware/results/h743zi-lifecycle-delta.json) |

表中均为 `PROTECTED_DEV_UNVERIFIED` 开发镜像。观察应用在预期异常后是否继续推进。内存用例包含栈、越界、其他应用和内核访问。设备用例检查定时器隔离。恢复用例检查重启代数，时间用例检查预算事件。通信测试的拒绝次数仅统计故障前确认的四轮。停止后逐轮核对另一应用的独立队列及状态值。异常数量不是测试失败数。普通 MPU 无法保证 DMA 或物理外设隔离，合法但错误的输出仍需业务检查。正式 Protected 和功能安全认证均未完成。

## 长时间观察

- **STM32F407VET6**　11 组，距烧录 12 小时 0 分 24 秒。各相邻采样点均符合进度检查，最后累计 10,867,589 轮。
- **STM32G474RCT6**　11 组，距烧录 12 小时 0 分 22 秒。各相邻采样点均符合进度检查，最后累计 10,800,059 轮。
- **STM32H743ZIT6**　11 组，距烧录 12 小时 0 分 20 秒。分成 2 段，最长一段 10 小时 38 分 43 秒。存在计数回退，原因未知。
- **H743 独立复测**　[重新烧录后的 8 份观测](ENDURANCE.md)覆盖 4 小时 0 分 15 秒，最后累计 4,807,573 轮。此前的回退仍保留。

[逐次观测和不连续记录](SOAK.md)单独检查时间、计数和镜像一致性。离散取样无法排除两次取样之间未被记录的瞬态。

## 板载和外部接口

- F407 的 [I²C2 台架](../tests/hardware/results/f407ve-oled-after-clear.json)只向 PB10/PB11 上地址 0x3C 的 OLED 发送关屏命令。ACK 无法验证屏幕亮度。
- H743 [只读识别外置 Flash](../tests/hardware/results/h743zi-qspi.json)，JEDEC ID 为 EF4017，SFDP 声明 8 MiB，未修改数据。
- [STM32F407VET6 bxcan](../tests/hardware/results/f407ve-bxcan.json) 内部回环完成 606 帧。未验证外部总线。
- [STM32G474RCT6 fdcan](../tests/hardware/results/g474rc-fdcan.json) 内部回环完成 1,037 帧。未验证外部总线。
- [STM32H743ZIT6 fdcan](../tests/hardware/results/h743zi-fdcan.json) 内部回环完成 1,224 帧。未验证外部总线。
- [STM32F407VET6 USART1](../tests/hardware/results/f407ve-uart.json) 发送计数增加 108 字节，主机收到 0 帧符合预期的数据。物理串口链路未证实。
- [STM32H743ZIT6 USART1](../tests/hardware/results/h743zi-uart.json) 发送计数增加 108 字节，主机收到 0 帧符合预期的数据。物理串口链路未证实。

G474 与 ESP32-S3 间的串口不属于这组测试。未更改 ESP32-S3 程序。没有在 F103 上烧录。QEMU 的 CPU 代理不覆盖实际板上引脚、电气条件或时序。

## 其他证据与复现

- [处理器执行记录](SCHEDULER_TRACES.md)和[架构时序假设](ARCHITECTURE_TARGETS.md)分别记录仿真、代理型号与条件证明。
- [配置与验证边界](VERIFICATION.md)、[实时性契约](REALTIME_TARGETS.md)、[就绪队列](READY_QUEUE.md)和[IPC 检查](IPC_VERIFICATION.md)列出模型范围和可信假设。
- [固件体积](../tests/performance/results/size.md)、[IPC 组合](IPC_SIZE.md)和[示例构建清单](../tests/performance/results/examples.json)分别报告链接结果，不作为硬件正确性的证明。
- [阶段状态](STATUS.md)列出各版本的构建、主机和仿真回归进度。最新限制见[已知问题](KNOWN_ISSUES.md)。

```powershell
. .\scripts\env.ps1
python tests/host/bench.py
python tests/performance/soak_report.py --check
python tests/performance/endurance.py --check
python tests/performance/hardware_report.py --check
python tests/performance/job_report.py --check --records
python tests/performance/jobs_hardware.py --check
python tests/performance/control_loop_report.py --check
python tests/performance/board_report.py --check
```

以上是离线复核，不需要连接实板。新一轮烧录和采样步骤见[台架说明](../tests/hardware/README.md)。
