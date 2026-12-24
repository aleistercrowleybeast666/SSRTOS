# SSRTOS 示例工程

下表列出当前模板的入口和验收目标。[历史清单](../docs/EXAMPLE_RESULTS.md)保留旧版本的容量和仿真记录，未覆盖 `protected_records`、`stepped_io`。每个子目录都是独立工程。在根目录执行 `. .\scripts\env.ps1`。源码用户还需执行 `cargo build --locked -p ss-cli`，Windows 工程包自带 `dist/ss.exe`。`ss catalog` 输出供 Studio 与 VS Code 共用的模板列表。下列示例没有输出实际电机控制信号。

```powershell
ss new "D:\Projects\Learning SSRTOS\FirstPipeline" ipc
ss build "D:\Projects\Learning SSRTOS\FirstPipeline"
ss verify "D:\Projects\Learning SSRTOS\FirstPipeline"
ss test "D:\Projects\Learning SSRTOS\FirstPipeline"
ss verify "D:\Projects\Learning SSRTOS\FirstPipeline" --simulation
```

`build` 生成普通镜像，`test` 另建仿真镜像。定义了 `[self_test]` 的 ARM 工程须检查结束码和异常次数。测试失败时 CLI 返回非零，成功报告留在 `.ss/simulation/report.md`。`verify` 独立复核相应目录中的已构建产物。请勿把仿真镜像烧入开发板。含物理引脚或外设的模板须先核对硬件，禁止未经确认连接与烧录。

## 基础与通信

| 模板 | 从哪里开始 | 验收要点 |
| --- | --- | --- |
| [minimal](minimal) | blink.c | 单线程心跳，无外部引脚，QEMU 启动检查 |
| [minimal_led](minimal_led) | led.c | 参考板 PD12，交叉编译，实板需确认 LED 引脚与极性 |
| [c_app](c_app) | encoder.c | 2 tick 一次边沿通知，检查完整 64 个脉冲和状态交替 |
| [rust_app](rust_app) | filter.rs | 安全 Rust 的八点均值和 tick 回绕差值，最后八点的均值为 73 |
| [mixed](mixed) | servo.c、controller.rs | C 经 C ABI 调用 Rust，Rust 回调 C，覆盖 i32 极值、饱和与零偏差 |
| [blocks](blocks) | source.c、transform.rs | MPU 分区内在 C 和 Rust 之间原址交接数据块，检查代数、排队顺序、旧句柄和回收 |
| [events](events) | source.c、consumers.rs | C 线程发布两路采样，Rust 控制线程消费命令，记录线程检查事件链汇合结果 |
| [frames](frames) | frames.c、responder.rs | C 端发起请求，Rust 端选择五种应答。验证字节流、完整消息、容量边界、等待超时和非消费读取 |
| [ipc](ipc) | pipeline.c | 信号量启动、事件组合与消费、队列阻塞、互斥统计和完成通知，校验平方和 89440 |
| [rust_dynamic](rust_dynamic) | pipeline.rs | Rust 动态线程、对象和应用私有堆，检查独占借用、归还和清零 |
| [dynamic](dynamic) | frames.c | 32 次按帧分配工作线程、队列和私有缓冲，检查配额、清零、旧句柄与输出 |
| [components](components) | sensor.c、filter.rs | C 发布、Rust 过滤，读取序号和代数，配置决定通道 |
| [display_demo](display_demo/README.md) | panel.c、ssd1306.c | F407VE 的 PB10/PB11，写图案、低对比度短显一次并关屏 |
| [storage_demo](storage_demo/README.md) | storage.c、w25q64.c | H743ZI 板载 W25Q64JV，识别、读状态和两次只读阵列检查 |
| [dual_storage](dual_storage/README.md) | control.c、card.c、audit.c | Protected 三应用，双存储所有者、日志与故障路由。默认用内存介质，无需接卡或改动外置 Flash |
| [multiboard_demo](multiboard_demo/README.md) | sampler.c、recorder.c | 三板共用 Protected 双应用，异步 RAM 文件、队列满与三条隔离的诊断流 |
| [bus](bus) | publisher.c、worker.c、archive.c | 状态直连、双队列主题、停读与部分投递、过期失效、RPC 的单请求和序号约束 |
| [driver](driver) | echo.c | [驱动包注册](../docs/DRIVER_PACKAGES.md)，SPI1 测试字回环，实物需独立夹具 |
| [services](services/README.md) | console.c、sensor.c | 无串口服务自检，检查工作队列、参数、日志、追踪、ROM 文件、看门狗与恢复 |
| [control_loop](control_loop/README.md) | plant.c、control.c | 每毫秒更新一次模拟对象和整数 PI 控制器，双向 State 端口、分区时间窗、软件看门狗，不驱动引脚 |
| [firmware_check](firmware_check/README.md) | updater.rs、fixture.rs | 固定缓冲分块接收、取消、拒绝错误目标或版本、校验签名，不写入 Flash |
| [telemetry](telemetry) | recorder.rs | Rust 定长采样、UDP 内存回环、FAT16 追加与重新挂载，无外设 |
| [rust_console](rust_console) | console.rs、sensor.c | Rust 串口控制台监督 C 应用，检查命令、资源权限、重启和日志 |
| [shell](shell) | system.toml | USART2 控制台、应用命令、日志、参数、工作队列、静态文件和生命周期 |
| [observer](observer/README.md) | observer.c、load.rs | 三应用四线程的 SSD1 无串口调试快照，观察运行状态与故障记录 |
| [partition](partition/README.md) | first.c、second.c | 故意不提交作业完成，检查时间分区、供给耗尽和调度记录 |

`bus` 的投递掩码对应 `[[connections]]` 声明顺序。第二次写入的 `delivered = 3` 表示直连状态和工作队列成功，`failed = 4` 对应已满的归档队列。应用收到 `SS_PARTIAL` 时直接重试整个扇出会导致重复处理。实例通过 RPC 在独立通道上读取总和 42。

`dynamic` 中热路径仅用事先设置上限的资源。应用堆指针释放后停止使用，线程结束不代为回收其未释放的独立对象。Standard 进程内指针与身份检查不能提供 MPU 隔离。

## 平台

[f103](f103)、[g474](g474) 和 [h743](h743) 提供 STM32 移植参考，配合 [硬件测试](../tests/hardware) 和 [架构仿真](../tests/simulation) 使用。[amp](amp) 是双核 RV32 virt 实验工程。[esp32c3](esp32c3) 和 [esp32s3](esp32s3) 的仿真入口同时执行 RAM 与 ROM 启动。参见 [多核说明](../docs/MULTICORE.md)。

| 实物模板 | 入口 | 验收范围 |
| --- | --- | --- |
| [f103_adc](f103_adc/README.md) | reference.c | F103C8 内部参考电压通道，交叉构建与权限检查 |
| [can_tickets](can_tickets/README.md) | echo.c | F407VE CAN1 静默内部回环、发送票据与独占复位权限，离线交叉构建 |
| [uart_frames](uart_frames/README.md) | receiver.c | F407VE USART2 RX 不定长 DMA 与 IDLE 有界接收，离线交叉构建 |
| [usb_cdc](usb_cdc/README.md) | client.c 或 client.rs | G474RE USB FS CDC 包回显。填写自己的 USB 标识后才能连接 |
| [stepped_io](stepped_io/README.md) | flash.c、console.rs | F407VE 单次片选 SPI、双 I²C 组合读、USART2 中断接收和 DMA 发送。需按示例接线 |
| [sd_read](sd_read/README.md) | card.c | F407VE 读取 SD 卡第零扇区，需实卡 |
| [sd_fat](sd_fat/README.md) | reader.rs | H743 的 Rust 应用只读打开 FAT 文件 STATUS.TXT，需实卡 |

## Protected 工程

以下工程由 system.toml 选择 Protected。内存、设备、恢复和时限四个模板仅在仿真分支注入测试故障。独立硬件注入使用台架专用源码。

**上板前注意**　`protected_access` 和 `protected_records` 的目标镜像也会主动触发一次 UsageFault，以检查所属应用停止后其他应用是否继续运行。仅在隔离台架上使用。

```powershell
ss new D:\Projects\Isolation protected_memory
ss build D:\Projects\Isolation
ss verify D:\Projects\Isolation
ss test D:\Projects\Isolation
ss verify D:\Projects\Isolation --simulation
```

| 模板 | 预期 CPU 异常数 | 验收要点 |
| --- | ---: | --- |
| [incremental](incremental) | — | 变更源应用头文件，比较依赖闭包、独立镜像和全局检查。内置仿真只检查启动 |
| [protected_app](protected_app/README.md) | 0 | 无故障注入与外设依赖的 Protected 起步模板，含时间窗、MPU 与停机策略 |
| [protected_small](protected_small) | 0 | 面向 4 KiB 分区的小容量 Protected 起步模板（适配 G431/G441 等小内存型号） |
| [serial_nor](serial_nor/README.md) | 0 | Protected 原生 Rust QUADSPI 只读异步服务（W25Q64JV Bank 1），需实板核对引脚 |
| [protected_access](protected_access/README.md) | 1 | 检查通信拒绝和审计，触发故障后继续核对发布者与监督者进度 |
| [protected_records](protected_records/README.md) | 1 | 通过队列和共享最新值传递 64 字节 C/Rust 数据，检查回送、故障隔离和后续帧 |
| [protected_memory](protected_memory) | 4 | 读取内核和其他分区、Rust 边界检查进入 panic、递归小栈帧触碰保护区，逐项核对异常并检查两帧心跳 |
| [protected_device](protected_device) | 1 | 拒绝未授权 SVC 与越权端点，拒绝直接读 TIM2_CNT，授权的 API 继续工作 |
| [protected_recovery](protected_recovery) | 3 | 持锁故障、私有队列清理、data/bss 重装、输出失效、停止重启风暴和两帧独立心跳 |
| [protected_timing](protected_timing) | 0 | 线程和应用预算均耗尽，检查现场恢复、作业重试、分区重置和停机，连续三帧监督 |

`protected_memory` 的读地址和第四分区的栈下界针对本配置，改动应用顺序、内存或栈大小后，应在 `partitions.json` 复核后同步调整检查。32 字节保护区可捕获按小步增长触及它的栈，不能保证捕获越过整个保护区的大步栈分配，也无法阻止应用自身的同分区越界写。Rust 越界由语言的安全检查触发。异常压栈不完整时不能信任现场 PC。

`protected_timing` 里的 `0x80` 和 `0x81` 是调度器写入的预算记录。它们不计入 CPU 异常数。`restart_job` 只用于声明为可重试的静态入口。作业重试保留私有数据，应用重启重建整个分区。示例的超时任务有意不提供 WCET，不能据此推断可调度性。

## 综合工程

[comprehensive](comprehensive/README.md) 将采集、估算、控制、记录、内部帧通信和 Shell 组合在六个 MPU 分区中。支持普通镜像的虚拟串口交互、仿真记录应用故障、单独停止与重启采集以及反馈超时归零测试。

## Armv6-M

[m0](m0) 在 QEMU 的 Cortex-M0 上让低优先级线程持续计数，高优先级线程每两个 tick 检查低线程进展、R4、R8 和 R11，共 256 轮。[m0plus](m0plus) 使用 Cortex-M0+ 编译选项，在 M0 指令集代理上运行纯 Rust 的事件与队列示例，检查 128 次发布。两种示例均无 GPIO 输出。[m33](m33) 在 MPS2 AN505 上创建两个带不同栈下限的线程，检查 PSPLIM、MSPLIM、通知以及抢占前后的浮点寄存器。运行 `ss test examples/m33` 后可用 `ss verify examples/m33 --simulation` 独立复核。更多信息见[移植说明](../docs/PORTING.md)。

## 双任务时间分析

[realtime](realtime) 包含两个周期作业、三个时间窗口、可运行的 C 程序和一套显式的时钟与切换假设。执行 `ss realtime examples/realtime --strict --require-latency` 生成[条件证明](../docs/REALTIME.md)。`ss test examples/realtime` 执行 16 轮，在帧内核对采样值发布先后、预算及任务时限。具体板卡须重新确定成本。

## 基准工程

[benchmark](benchmark/README.md) 的 14 个测量区间覆盖调度、IPC、MPU、预算和重启。输出含样本量、最小值、中位数、P95、最大值及区间中的额外中断次数。

## 社区驱动

设备驱动导入示例见 [SPI 回环](driver/README.md)，分步协议见 [stepped_io](stepped_io/README.md)。历史外部传感器示例因许可未确认已排除。

## 检查全部模板

`python tests/host/all_examples.py` 在各工程的 .ss 目录重建目标固件并运行 QEMU，再用 CLI 复核映像与证据。双核 virt 只有仿真。两种模式使用相同的构建和复核命令，`system.toml` 选择模式。Protected 的制品复核通过仅表示该范围符合要求。Windows 包用户可先设置 `$env:SSRTOS_CLI=(Resolve-Path .\dist\ss.exe).Path`。需要 ARM、RISC-V、Xtensa 和 Lean 环境。一般测试不会访问探针。指定模板名可以缩小范围，例如 `python tests/host/all_examples.py minimal ipc realtime`。默认结果位于 target/acceptance/examples.json。带自检的模型核对返回码和预期异常，其他工程的仿真可能仅覆盖首次分派和时钟。外设实物和串口回环须另行验证。
