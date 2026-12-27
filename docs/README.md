# SSRTOS 开发文档

从[首页](../README.md)创建工程，或直接读[添加一个 C 线程](APPLICATION_DEVELOPMENT.md)。SSStudio、VS Code 和 `ss` 共用两份 TOML。修改工程后先运行 `ss validate`，再构建和复核。最终烧录前请核对板名、芯片、镜像和调试器。

[Alpha 使用范围](ALPHA_RELEASE.md) · [Open the English guide](QUICKSTART.en.md) · [性能与资源](PERFORMANCE.md) · [变更](../CHANGELOG.md)

## 第一次使用

| 任务 | 阅读顺序 |
| --- | --- |
| 从空工程开始 | [推荐目录与构建、Agent 直接编辑、SSStudio 图解](PROJECT_START.md) |
| 准备开发环境 | [Windows x64](WINDOWS.md) · [SSStudio](../tools/studio/README.md) · [VS Code](../tools/vscode/README.md) · [English](QUICKSTART.en.md) |
| 新建或导入工程 | [准备参考工程](WINDOWS.md#准备参考工程) · [模板列表](../examples/README.md) · [配置与 IOC 导入](CONFIGURATION.md) · [应用和线程](APPLICATION_DEVELOPMENT.md) |
| 调用内核 | [API 用法](API.md) · [C / Rust 接口索引](API_INDEX.md) · [就绪队列](READY_QUEUE.md) |
| 选择隔离方式 | [Standard / Protected](PROTECTED.md) · [时间保护](TIME_PROTECTION.md) · [验证结论如何读](VERIFICATION.md) |
| 移植或换芯片 | [离线选型页](STM32_MODES.html) · [STM32 运行能力与验证记录](PROTECTED_PORTS.md) · [料号表](STM32_SUPPORT.md) · [分层架构](ARCHITECTURE.md) · [STM32 平台和时钟](STM32_PLATFORM.md) · [移植契约与模板](PORTING.md) · [静态检查](PORT_STATIC.md) · [F103C8](F103.md) |

需要单文件图文版时，在完整 SDK 根目录用 PowerShell 7.4 或更新版本运行 `./scripts/build-project-guide.ps1`。生成的 `dist/SSRTOS-Project-Start.html` 自带截图，无需网络。已有同名文件时用 `-OutputFile` 指定其他 HTML 文件名，或用 `-Force` 更新。

## 写功能

| 任务 | 接口与示例 |
| --- | --- |
| 在线程之间传递数据 | [IPC](IPC_VERIFICATION.md) · [事件链](EVENTS.md) · [应用内块池](BLOCKS.md) · [流与消息](../examples/frames) |
| 应用间直连、主题与共享读者 | [端口、记录与版本](RECORD_PORTS.md) · [消息总线](../examples/bus) · [混合语言](../examples/protected_records) |
| 操作芯片外设 | [设备权限](DEVICE_PERMISSIONS.md) · [开发接口](DRIVER_DEVELOPMENT.md) · [分步 SPI / I²C / UART](STEPPED_IO.md) · [模拟采集](ANALOG.md) · [定时器](TIMER_CONTROL.md) · [SD 读](SD_READ.md) |
| 添加第三方芯片驱动 | [包管理与审查](DRIVER_PACKAGES.md) · [SPI 回环](../examples/driver/README.md) |
| 多介质和故障记录 | [存储服务](STORAGE.md) · [双实例](../examples/dual_storage/README.md) · [文件系统适配](../community/storage/README.md) |
| 组合服务与调试 | [日志、命令、Shell 与可选服务](SERVICE_GUIDE.md) · [观察线程和故障](INSPECTION.md) · [服务工程](../examples/services) |

## 工程评估

在本地打开[离线验收页](acceptance/CURRENT.html)，按模式和功能选择参考范围。点击条目可查证据、实现和复验命令。物理 WCET 等研究扩展另列。

- [当前验收矩阵](acceptance/MATRIX.md)按 A–E 分开列出判据，另有[历史功能和保护验收](acceptance/README.md)。先查[已知问题](KNOWN_ISSUES.md)，再选板卡报告。
- [工程报告](acceptance/ENGINEERING.md)汇总使用条件、未解决问题、缺陷复验及复用边界。[双向追踪](acceptance/TRACEABILITY.md)可从源码、试验或镜像反查需求。
- [当前制品和实验](../tests/alpha/README.md) · [八项时序](acceptance/ALPHA_TIMING.md) · [计数边界](acceptance/ALPHA_BOUNDARY.md) · [覆盖与复核](ALPHA_REVIEW.md)。
- 既有资料包括[三板制品](acceptance/BOARD_CHANGES.md) · [Protected 回归](acceptance/PROTECTED_RUNS.md) · [覆盖和复杂度](acceptance/QUALITY.md)。
- [Flash、RAM 与时序样本](acceptance/MEASUREMENTS.md)配合[实时分析](REALTIME.md)、[任务轨迹](JOB_TRACE.md)、[驱动时间边界](DRIVER_TIMING.md)使用。具体任务的 WCET 和整机时限由项目论证。
- [安全手册](SAFETY_MANUAL.md)描述集成责任。[增量复查](INCREMENTAL.md)、[DMA 模型](DMA_MODEL.md)和[验证边界](VERIFICATION.md)给出哪些证据可复用。
- [受控实板测试](BENCH_RUNS.md)与[离线回放](../tests/acceptance/README.md)使用不同入口。没有硬件时可先做主机测试。
- [当前进度](STATUS.md) · [依赖与许可证](DEPENDENCIES.md) · [贡献](../CONTRIBUTING.md) · [历史报告和研究](history/README.md)
