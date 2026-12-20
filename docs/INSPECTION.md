# 在线查看线程、预算与故障

没有接通 UART 时，可通过 CMSIS-DAP 读取控制台主动发布的状态。读取过程不复位、不停核，不向板端发送 Shell 命令。SSStudio 和 VS Code 共用“调试与串口”页。开发者可以先用 QEMU 检查相同的解码流程。

## 快速试用

```powershell
ss new .\watch observer
ss test .\watch
ss verify .\watch --simulation
ss-verify .\watch simulation --snapshot .\watch\.ss\simulation\inspection.bin
ss build .\watch
ss inspect .\watch --adapter cmsis-dap
```

最后一条命令只预演。本例目标为 STM32F407VET6、SWD-HSI，使用内部时钟，无外部引脚。只在核对供电、芯片、接线和板上程序后运行实机命令，烧录会覆盖程序。换用其他板型时同步修改两份配置并重新构建，针对已有硬件测试板也可使用 `python tests/hardware/prepare.py g474rc observer` 等命令。

```powershell
ss flash .\watch --adapter cmsis-dap --probe $serial --confirm STM32F407VET6@SWD-HSI --execute
ss inspect .\watch --adapter cmsis-dap --probe $serial --confirm STM32F407VET6@SWD-HSI --execute --json
```

工作台先新建 observer 工程。在构建页运行 QEMU 后，打开调试页即可看到“仿真结果”。实板先构建和烧录普通固件，在同一页面选择 cmsis-dap 并填写探针序列号和板卡确认，然后点击“在线读取快照”。这是单次读取。**发布时刻、仿真停止时刻、主机读取时刻可能不同。** 连续读取相同序号不能证明系统仍在前进。

## 在自己的工程接入

在 `system.toml` 已有的 `[services]` 表中设置 `shell = "console"` 和 `debug_snapshot = true`。console 要对应实际应用。仅用快照无需配置 UART。由该应用的普通线程调用下列任一接口。

| 语言 | 接口 | 返回 |
| --- | --- | --- |
| C | `ss_service_debug_publish()`，头文件 `ss_service.h` | `SS_OK` 或错误码 |
| Rust | `ss::service::debug_publish()` | `ss::Result` |

- 默认关闭。开启后使用 Standard、静态应用、MPU、主 SRAM，关闭 D-cache。现支持 F407、G474 和 H743，最多 8 个应用和 16 个线程。错误组合报 SS335。关闭时不生成 SVC 121 和缓冲区。如有调用，须同时移除。
- 内核仅接受 Shell 所属应用的发布请求。应用和线程的汇总范围与 Shell 查询一致。故障只允许查看自身和 supervises 授权的应用，其他槽位全部置零。调试器自身属于受信任台架。本设计不会限制外部调试器的物理能力。建议在交付固件关闭调试功能。
- 调用在一次串行化的 SVC 内完成。执行成本随应用、线程数增加。它会推迟中断响应，开发者须将成本计入系统开销和中断屏蔽预算。没有周期性自动发布。主动限频，避免在高优先级控制循环中频繁调用。
- 线程状态是调度队列状态。就绪线程还需满足预算、时间窗口和应用状态等条件才能运行。CPU 节拍包括被中断线程承担的内核时间。栈深只取保存现场的观测值，不能用它直接缩小栈。线程预算或应用预算关闭时余量为空。

## SSD1 记录与复核

全部字段为小端 u32，字节数为 `4 × (16 + 4 × 应用数 + 16 × 线程数 + 80 + 1)`。示例占 692 B。内核 RAM 地址和长度从已复核的 ELF 取得，用户不能在命令行指定地址。读取前会核对普通构建的输入、工具和 ELF。读取期间取回各 Flash 段逐字节比对并核对 VTOR。读取失败或没有完整结果时应检查发布线程、板上程序和调试连接。

| 位置 | 字段 |
| --- | --- |
| 字 0..15 | 发布序号、SSD1、总字数、应用数、线程数、控制台应用、发布线程、核心节拍、累计节拍低高字、空闲节拍低高字、时间调度开关、仿真标志、每拍时钟数、可见故障位图 |
| 每应用 4 字 | 阶段、启动代数、故障数、Shell 可控位 |
| 每线程 16 字 | SS_QUERY_THREAD 和 SS_QUERY_BUDGET 各 8 字，按配置顺序 |
| 8 个故障槽 | 从新到旧，每槽为 SsFault 的 10 个字段，隐藏槽为全零 |
| 尾字 | 同一发布序号 |

发布时先置奇数，经过内存屏障写记录和偶数尾字，再通过屏障提交首字。主机分别在批量读取前后读首字，仅接受前后、记录首尾四者相等且非零的偶数。此方法要求读取期间没有断电、复位或遍历整个序号空间。主机尝试四次，选择最后一份完整数据。SWD 总线访问仍可能影响执行时间。

`ss verify --simulation` 从原始数据重新计算摘要并比对报告。`ss-verify PROJECT build --snapshot FILE` 只按配置解码给定文件，不核验线缆、采集时间或来源，也不将其视为实板证明。实机 JSON 中 `raw_hex` 可用 Python `bytes.fromhex` 还原。解码器检查发布序号、配置、CPU 计数、栈范围、预算、可见性和归属等。总 CPU 计数在各线程计数尚未饱和时必须与累计节拍一致。观察成功不会将正式 Protected 状态改为已验证。

## 验收

`python tests/host/observer.py --matrix` 会从两份配置生成三板镜像并运行仿真和离线检查。例程同时让两个应用用尽预算，最近 8 个故障槽中只返回受监督的 load 记录，另 4 槽必须保持为零。无权发布的 C 和 Rust 线程均检查拒绝路径。验证脚本还会检查截断、混合发布序号、错误镜像以及摘要与原始数据不一致。详见 [示例](../examples/observer/README.md) 和 [硬件记录](../tests/hardware/README.md)。

## 实板复核

对 Standard 观察器执行一次在线读取并独立解码同一份 SSD1 字节。三板各见 4 个线程和 4 条监督范围内的故障，历史年龄依次为 1、3、5、7。读取时没有暂停内核或改写目标。实板最后一个有效发布的节拍和序号见 [F407VE](../tests/hardware/results/f407ve-observer-inspect.json) 的 6303 / 128、[G474RC](../tests/hardware/results/g474rc-observer-inspect.json) 的 6003 / 122 和 [H743ZI](../tests/hardware/results/h743zi-observer-inspect.json) 的 6103 / 124。主机采样时刻各异，不比较其运行速度。
