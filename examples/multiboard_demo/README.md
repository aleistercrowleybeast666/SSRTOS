# 同一套采样与记录应用运行在三块板上

这个示例用片内 HSI、RAM 和两个 MPU 分区，不接 GPIO、串口或存储卡。硬件版重复运行，仿真版在成功完成 16 次往返后退出。开始前按[开发教程](../../docs/APPLICATION_DEVELOPMENT.md)配置环境，选择一个空目录。

```powershell
ss new target/demo/multiboard_demo multiboard_demo --mcu STM32G474RCT6
ss test target/demo/multiboard_demo
ss verify target/demo/multiboard_demo --simulation
ss build target/demo/multiboard_demo
ss verify target/demo/multiboard_demo
```

可将 MCU 换为 `STM32F407VET6` 或 `STM32H743ZIT6`。在 SSStudio 的新建工程中选同名模板及芯片即可。CLI 以项目目录名命名新工程。使用专用 SWD 读数时目录末级保留 `multiboard_demo`，按[台架流程](../../tests/hardware/README.md)指定探针、确认板型和前 128 KiB 的覆盖范围，执行 `ss observe` 时加 `--seconds 1.72 --halt-check`。此操作会暂停处理器读两次，不适合测中断响应。只核对历史样本可运行 `python tests/acceptance/demos_live.py`。

## 一帧中发生了什么

`system.toml` 设定 500 Hz 节拍。40 tick 的一帧分成两个窗口。启动第一帧用于建立初始状态。此后 [sampler.c](sampler.c) 先向容量 1 的普通日志通道连续发送两条消息，第二条必须立即报告已满。高频二进制记录和模拟故障事件仍各有一个空位。再提交一项 4 字节的请求，奇数轮写 RAM 文件，偶数轮读回前次结果。

[recorder.c](recorder.c) 在自己的窗口核对每个队列的代数、序号、长度和内容，执行一次存储操作并应答。下一帧采样端核对应答和数据，才更新带提交标记的报告。读取的 `faults` 为合成诊断记录数，处理器异常预期为零。故障记录、日志和实验数据共用服务进程，各有独立队列。应用没有存储设备的直接访问授权。

## 如何判断结果

| MCU | Flash 编程字节 | RAM 装载或预留字节 | 两次读数间完成轮数 | 文件写 / 读 | 已满返回 / 二进制 / 合成故障 |
| --- | ---: | ---: | ---: | ---: | ---: |
| F407VE | 75,598 | 50,968 | 21 | 11 / 10 | 21 / 21 / 21 |
| G474RC | 75,678 | 50,968 | 22 | 11 / 11 | 22 / 22 / 22 |
| H743ZI | 77,310 | 50,968 | 21 | 10 / 11 | 21 / 21 / 21 |

[实板记录](../../tests/acceptance/validation/multiboard.json)包含实际 ELF、配置、SDK、运行库与编译器身份，三板使用相同的应用和 `system.toml` 摘要。F407 和 G474 采用 M4 运行库，H743 使用 M7 版本。日志容量、测量时长和代码只代表该配置。吞吐率、外部存储和持久化均不能由此推出。

`.ss/build/services.json` 记录两级预算、线程类别和五个队列。每个应用有 20 tick 毛供应，15 tick 应用预算，12 tick 线程预算。给定每帧中断 1 tick、系统开销 2 tick 的假设，最坏相位的 40 tick 区间按最多跨两帧预留 6 tick，得到条件性净供应 14 tick。实际可用量还受 12 tick 线程预算限制。没有填入任务 WCET，调度可行性保留 UNKNOWN。两个线程都配置截止期用于观测，可按[服务说明](../../docs/SERVICE_GUIDE.md)取消 BestEffort 的业务截止期。
