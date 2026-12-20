# 在线查看线程、预算与故障

`ss inspect` 通过 CMSIS-DAP 读取 Standard 控制台主动发布的 SSD1 快照。读取路径不复位、不停核、不写目标，也不发送 Shell 命令。SSStudio 和 VS Code 共用调试页。先用 QEMU 验证配置和解码。需要启停应用时见[控制台命令与授权](SERVICE_GUIDE.md#用命令观察和控制应用)。Protected 的硬件计费另用[预算计数与区间轨迹](TIME_PROTECTION.md)，不使用 SSD1。

## 快速试用

```powershell
ss new .\watch observer
ss test .\watch
ss verify .\watch --simulation
ss-verify .\watch simulation --snapshot .\watch\.ss\simulation\inspection.bin
ss build .\watch
ss verify .\watch
ss inspect .\watch --adapter cmsis-dap
```

最后一条命令只预演。本例目标为 [STM32F407VET6、SWD-HSI](../examples/observer/hardware.toml)，使用内部时钟，工程限定前 128 KiB Flash，无外部引脚。换板时同步检查两份配置并重新构建。仓库中的 G474RC 台架可用 `python tests/hardware/prepare.py g474rc observer` 生成对应工程，不能沿用 F407 的确认字符串。

若已获授权且板上就是这次复核的普通固件，先把 `$serial` 设为已核对的探针序列号。确认供电、板卡、目标身份、固件和负载隔离后，单独执行只读命令。

```powershell
ss inspect .\watch --adapter cmsis-dap --probe $serial --confirm STM32F407VET6@SWD-HSI --execute --json
```

板上固件不一致时停止读取并核对原因。需要安装新镜像时，另走[台架烧录与读回流程](../tests/hardware/README.md)。烧录会改写 Flash。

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
- 线程状态是调度队列状态。就绪线程还须满足预算、时间窗口和应用状态等条件才能运行。线程和空闲计数是运行时按节拍归属的采样值，亚节拍切换或异常代价可能改变采样结果。它们不能提供每条指令的耗时、最大执行时间或 Protected 的 TIM5 结算量。栈深只取保存现场的观测值，不能据此直接缩小栈。线程预算或应用预算关闭时余量为空。

## SSD1 记录与复核

[目标发布端](../arch/arm/inspection.rs)使用小端 u32，字节数为 `4 × (16 + 4 × 应用数 + 16 × 线程数 + 80 + 1)`。示例占 692 B。内核 RAM 地址和长度从已复核的 ELF 取得，用户不能在命令行指定地址。[采集工具](../tests/hardware/inspection.py)先由运行器核对普通制品判据、输入、工具和 ELF。在线读取时逐字节比较各 Flash 装载段，要求 VTOR 为 `0x08000000`，同时记录 CFSR。CFSR 是读取时的寄存器值，需与发布时的故障记录分开解读。

| 位置 | 字段 |
| --- | --- |
| 字 0..15 | 发布序号、SSD1、总字数、应用数、线程数、控制台应用、发布线程、核心节拍、累计节拍低高字、空闲节拍低高字、时间调度开关、仿真标志、每拍时钟数、可见故障位图 |
| 每应用 4 字 | 阶段、启动代数、故障数、Shell 可控位 |
| 每线程 16 字 | SS_QUERY_THREAD 和 SS_QUERY_BUDGET 各 8 字，按配置顺序 |
| 8 个故障槽 | 从新到旧，每槽为 SsFault 的 10 个字段，隐藏槽为全零 |
| 尾字 | 同一发布序号 |

发布时先置奇数，经过内存屏障写记录和偶数尾字，再通过屏障提交首字。主机分别在批量读取前后读首字，仅接受前后、记录首尾四者相等且非零的偶数。此方法要求读取期间没有断电、复位或遍历整个序号空间。主机尝试四次，选择最后一份完整数据。SWD 总线访问仍可能影响执行时间。

`ss verify 工程 --simulation` 从原始数据重新计算摘要并比对报告。`ss-verify PROJECT build --snapshot FILE` 只按配置解码给定文件，不核验线缆、采集时间或来源。实机 JSON 中的 `raw_hex` 可用 Python `bytes.fromhex` 还原。[解码器](../tools/verify/src/inspection.rs)检查发布序号、配置、CPU 计数、栈范围、预算、可见性和归属等。线程计数尚未饱和时，所有线程和空闲节拍之和须与累计节拍一致。

|现象|应检查的内容|
|---|---|
|`SS335`|`debug_snapshot` 与模式、MPU、控制台、RAM、缓存或应用线程数不匹配|
|`SS719`、`SS720`|普通镜像或报告过期、摘要或模式不一致。先核对源版本和配置，再重新构建及复核|
|`SS732`|检查控制台是否主动发布、探针连接、目标镜像、记录长度和发布序号。保留失败原文|
|仿真显示 `available = false`|全零缓冲区表示本次尚无发布。真实采集不把全零数据当作有效快照|

## 验收

`python tests/host/observer.py --matrix` 会从两份配置生成三板镜像并运行仿真和离线检查。例程同时让两个应用用尽预算，最近 8 个故障槽中只返回受监督的 load 记录，另 4 槽必须保持为零。无权发布的 C 和 Rust 线程均检查拒绝路径。验证脚本还会检查截断、混合发布序号、错误镜像以及摘要与原始数据不一致。详见 [示例](../examples/observer/README.md) 和 [硬件记录](../tests/hardware/README.md)。

## 实板复核

保留两批 Standard 观察器的原始记录。每个单元格为最后取得的完整发布的**累计节拍 / 发布序号**。每份快照 692 B，包含 4 个线程，4 条可见故障位于年龄 1、3、5、7。可见性位图为 `0xaa`。记录中 `matched_elf` 为真，`writes` 与 `halted_for_sampling` 均为假。读取前后的物理运行条件仍须单独核对。

|记录|F407VE|G474RC|H743ZI|
|---|---|---|---|
|早期独立快照|[6303 / 128](../tests/hardware/results/f407ve-observer-inspect.json)|[6003 / 122](../tests/hardware/results/g474rc-observer-inspect.json)|[6103 / 124](../tests/hardware/results/h743zi-observer-inspect.json)|
|[D9，80653ae](../tests/acceptance/checkpoints/D9.json) 的 `*-observer`|6303 / 128|6803 / 138|6203 / 126|

原记录的完整性检查和解码只对应各自的 ELF 与快照。采样时刻不同，不能按这些数字比较运行速度或推断跨版本连续运行。
