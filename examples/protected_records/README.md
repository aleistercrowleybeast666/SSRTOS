# 跨应用传递 C/Rust 定长数据

此工程会在第 5 帧主动触发一次 UsageFault。仅在仿真或与执行器隔离的板上使用。参考配置为 STM32F407VET6、内部时钟、无引脚，Flash 限定在前 128 KiB。

```powershell
ss new sensor_demo protected_records
ss test sensor_demo
ss verify sensor_demo --simulation
ss build sensor_demo
ss verify sensor_demo
```

[配置](system.toml)在 500 Hz 下安排三个依次执行的 20 tick 窗口。三方使用同一份 64 字节协议，每帧有轮次、反码和 28 个 16 位通道值。代码展示如何由 C 发送、Rust 读取及回送、C 核对。

1. [发布者](publisher.c)通过一个端口同时写入直连队列和两个共享最新值读者。
2. [候选应用](candidate.rs)在 Rust 中解码并回送前四帧。第五帧发送后立即触发测试故障，停止时必须清除尚未读取的回送内容。
3. [监督者](supervisor.c)检查完整字段、时间戳、版本、序号和代数。读者停止后，原队列和另一个共享读者仍须继续推进。

仿真完成 25 帧后期望 `RESULT 0 FAULTS 1`，期间还检查长度不等、指针重叠、错误方向以及用标量接口访问结构化端口的拒绝路径。实板继续运行，监督者通过 `s_bench_report` 保留最近一次一致的进度和故障现场。该示例不驱动真实传感器。

从源码仓库运行 `ss test examples/protected_records` 后，可执行 `python tests/host/record_ports.py --elf`，在临时副本中检查 12 种布局表错误以及进度解码边界。
