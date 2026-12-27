# <img src="website/mark.svg" alt="" width="36" height="36" align="absmiddle"> SSRTOS

**Static & Stable Real-Time Operating System** · 静态稳定实时操作系统

SSRTOS 面向 SilverStar 科学探空实验、多传感器采集、机器人控制和其他嵌入式工程。内核用 Rust `no_std` 实现。一个工程可以同时包含 C 和 Rust 线程，按应用划分资源和故障边界。小工程只启用要用的功能，需要隔离时再为各应用配置 MPU、时间窗和设备权限。

**[v0.1.0-alpha.1 本地候选版](docs/ALPHA_RELEASE.md)** · [变更记录](CHANGELOG.md) · [三板性能与资源](docs/PERFORMANCE.md) · [已知问题](docs/KNOWN_ISSUES.md)

先用 `components` 跑通 C 与 Rust 通信，或用 [dual_storage](examples/dual_storage/README.md) 试验两个独立的 Protected 记录服务。当前可本地评估，公开分发仍在[核查](docs/LICENSE_REVIEW.md)。原生卡与外置 NOR 部分能力为 Experimental。

[开发文档](docs/README.md) · [Windows 工程包](docs/WINDOWS.md) · [示例](examples/README.md) · [公共 API](docs/API.md) · [STM32 料号与构建记录](docs/STM32_SUPPORT.md) · [移植](docs/PORTING.md) · [离线验收页](docs/acceptance/CURRENT.html) · [验收矩阵](docs/acceptance/MATRIX.md) · [四板验证与未决项](tests/alpha/CLOSEOUT.md) · [调度分析](docs/acceptance/ALPHA_SUPPLY.md) · [双向追踪](docs/acceptance/TRACEABILITY.md) · [历史结果](docs/acceptance/README.md) · [English](docs/QUICKSTART.en.md)

**Protected 有三种历史实测型号**　STM32F407VET6、STM32G474RET6 和 STM32H743ZIT6。三块 F407 使用同一料号。见[四站有线长测](tests/alpha/PORT_NIGHT.md)、[G474 应用观测](tests/alpha/G474_APPLICATION.md)与[两板片内外设](tests/alpha/PORT_DEVICES.md)。F4、G4、H7 中 579 个可用 Protected 的条目已逐一核查起步镜像，81 个同组原生条目各核查 4 份设备镜像。这些软件比对结果不增加实测型号数。

[离线选型页](docs/STM32_MODES.html)可以直接下载并在浏览器打开，按料号查看模板、移植限制、代表镜像和历史硬件记录。选 STM32 时，也可在 SSStudio 的“已安装平台”按[运行能力与验证记录](docs/PROTECTED_PORTS.md)筛选，或运行 `ss stm32 modes --filter G474 --json`。用 `ss assess --mcu STM32G474RET6 --json`、`ss assess board.ioc --json` 和 `ss assess . --json` 分别检查型号、IOC 和实际工程。能选 Protected 的型号也可选 Standard。[全系列构建表](docs/STM32_STARTERS.md)汇总独立链接和资源占用。[F4、G4、H7 代表验证](docs/STM32_REFERENCE.md)区分起步软件一致、平台差异和本型号实测。[原生料号表](docs/STM32_SUPPORT.md)列出限制，实板记录只适用于原配置和镜像。通用目标的 [HAL/LL 外设](docs/STM32_VENDOR.md)限 Standard。见[离线复核和迁移说明](docs/HANDOFF.md)。

## 快速开始

想从空工程开始，请看[推荐目录、Agent 命令行和 SSStudio 图解](docs/PROJECT_START.md)。两条建项路径都可离线运行。

首次使用建议选择 [Windows x64 开发包](docs/WINDOWS.md)。完整解压到短路径，进入含 `manifest.json` 的目录。用 Python 3.11 或更新版本运行 `python scripts/release.py --check-installed`。只需查结果时，可以直接打开[离线验收页](docs/acceptance/CURRENT.html)。

Windows x64 首次使用可选 **SSStudio-Portable**。完整解压后双击首层 `SSStudio.exe`。要在资源管理器里双击工程，运行一次 `Associate.cmd`。以后双击 `工程名.ssrtos` 即可进入工程结构图。旧工程可以打开任一配置 TOML，在 TOML 页点「生成 .ssrtos」。参见[便携版与文件关联](docs/WINDOWS.md#ssstudio-便携版)。

命令行从便携版的 `sdk` 目录打开 PowerShell 7。使用原版 Windows SDK 包时，从解压根目录操作，桌面入口仍为 `dist\SSStudio.exe`。编译固件还需要 Rust 1.90、目标标准库和 Arm GNU Toolchain 14.3.Rel1。仿真需要 QEMU 和 Arm GDB，Protected 需要 Lean 4.19.0。参考[工具与环境](docs/WINDOWS.md)配置 PATH 或 `SS_TOOLS`。环境脚本仅修改当前会话。

在图形界面中选择「新建工程 → components」，选择目标型号，保存后依次验证、构建和复核。也可以在解压根目录运行下列命令。

```powershell
. .\scripts\env.ps1
ss doctor
$p = 'D:\Projects\MyController'
ss new $p components --mcu STM32F407VET6
ss validate $p
ss build $p
ss verify $p
ss report $p
```

从 Git 或 SDK 源码包开始时，先加载同一环境脚本，再运行 `rustup target add thumbv7em-none-eabihf` 和 `python scripts/build-cli.py`。后者会在 Windows 中文目录下自动分离工具的链接输出，见[从源码包开始](docs/WINDOWS.md#从源码包开始)。新工程使用尚未存在的目录。上面的步骤生成和检查 `.ss/build/firmware.elf`，不会连接板卡。`.ss/build/report.md` 给出布局、Flash、RAM 与检查结果。可加 `--json` 供编辑器或脚本读取。

**先在电脑上跑通。** `ss test $p` 运行模板的 CPU 仿真，`ss verify $p --simulation` 单独核对 `.ss/simulation`。只将实际目标构建的镜像用于烧录。外设依赖不满足的模板可能只支持目标构建。

**添加应用。** 打开 [hardware.toml](examples/components/hardware.toml) 核对芯片、时钟和可用资源，在 [system.toml](examples/components/system.toml) 选择运行模式、线程、通信和权限。模板的 C 采样线程发布数据，Rust 线程读取最新状态。按[应用开发教程](docs/APPLICATION_DEVELOPMENT.md)添加第三个线程并再次构建。

**准备三板工程。** 加载环境后运行 `python scripts/prepare-examples.py 'D:\Projects\ThreeBoards'`，在新目录打开 `START.html`。用 `--sources-only` 可只创建并校验配置。见[准备参考工程](docs/WINDOWS.md#准备参考工程)。

## 第一次上板

用 `ss catalog` 查看各模板的 `starter_mcus`。M4/M7 的 `minimal`、`components`、`mixed`、`rust_app`、`bus`、`services`、`control_loop` 和 `protected_records` 可指定下表中的具体型号。显式指定型号只创建内部时钟、无外设引脚的 `SWD-HSI` 起步配置，默认限制编程范围。自定义板须复核电源、引脚、时钟、存储和探针连接。

| 型号 | 内核 | 起步配置 | 本轮范围 |
| --- | --- | --- | --- |
| STM32F407VET6 | Cortex-M4F | 16 MHz，Flash 前 128 KiB | [HSI 16、PLL 96](docs/acceptance/BOARD_CHANGES.md) / [144 MHz](docs/PERFORMANCE.md) · [I²C OLED](examples/display_demo)、[实卡和双端通信](tests/alpha/FOUR_BOARDS.md) |
| STM32G474RCT6 | Cortex-M4F | 16 MHz，Flash 前 128 KiB | [HSI 16、PLL 80](docs/acceptance/BOARD_CHANGES.md) / [120 MHz](docs/PERFORMANCE.md) · [跨板通信](examples/multiboard_demo) |
| STM32H743ZIT6 | Cortex-M7 | 64 MHz，Flash 前 128 KiB | [HSI 64、PLL 128](docs/acceptance/BOARD_CHANGES.md) / [160 MHz](docs/PERFORMANCE.md) · [外接 NOR](examples/storage_demo)、[独立卡与 NOR](tests/alpha/FIELD30.md) |
| STM32F103C8T6 | Cortex-M3 | 8 MHz，64 KiB，`minimal` | [Standard 交叉构建和 CPU 代理](docs/F103.md)，没有本型号实板结果 |

**核对板卡和启动地址。** G474RC 是构建配置，实测台架为 G474RET6，不能由此声称 RCT6 已单独验证。默认镜像从 `0x08000000` 开始，覆盖已有启动程序。带升级分区的设备先读[布局说明](docs/SAFETY_MANUAL.md#已有启动程序的板卡)。

下面是 F407VE 和 CMSIS-DAP 的例子。先断开功率输出和危险负载，确认已有固件可被覆盖。选择目标探针，检查 `ss identify` 的型号和读回值。SWD 识别不能单独判定芯片封装。板名与型号以自己的 `hardware.toml` 为准。

```powershell
$probe = Read-Host 'CMSIS-DAP serial'
ss identify $p --adapter cmsis-dap --probe $probe --confirm STM32F407VET6@SWD-HSI --execute
ss flash $p --adapter cmsis-dap --probe $probe
```

上一条烧录命令仅输出计划。核对无误后以下命令会**覆盖内部 Flash 对应扇区**。

```powershell
ss flash $p --adapter cmsis-dap --probe $probe --confirm STM32F407VET6@SWD-HSI --execute
```

模板没有亮灯或串口输出。可按[运行观察](docs/INSPECTION.md)检查线程与故障，或用[台架方法](docs/BENCH_RUNS.md)复现指定测试。CLI 也有 `ss help flash`、`ss help debug`。

## 如何选模式

| 工程目标 | 建议起点 | 要做的配置 |
| --- | --- | --- |
| 轻量控制、采样、已有 C 项目 | Standard · [minimal](examples/minimal) | 优先级、栈、资源容量。可启用有界动态资源。按需选择 MPU。 |
| 多应用容错、限制失控线程 | Protected · [protected_records](examples/protected_records) | 静态资源、分区、预算和时间窗、设备授权、O0、禁 LTO、Lean、影响分析和最终制品复核。 |

只有这两种模式，均由 `system.toml` 决定，使用相同的构建和烧录命令。[Protected](docs/PROTECTED.md) 的隔离粒度是应用，同一应用的多个线程共享内存。SSRTOS 分别检查[系统功能](docs/acceptance/MATRIX.md#a)和[系统保护能力](docs/acceptance/MATRIX.md#b)。开发者负责用户算法、设备接线、任务时限和整机验收。查看[时序与资源报告](docs/acceptance/MEASUREMENTS.md)时要区分条件上界、样本峰值和未知量。

用 `python tests/acceptance/scope.py --assess Protected` 查看共同参考范围。可按[验收操作](tests/acceptance/README.md)追加实际要用的外设、服务或时间要求。严格 WCET、完整处理器模型及模型至机器码的证明归入[研究附录](docs/acceptance/MATRIX.md#research)。已承诺的时限和隔离仍需单独验证。

平台移植和设备能力分开评估。SSRTOS 负责驱动接口、授权、错误处理和[所声明的故障恢复](docs/acceptance/DEVICE_RECOVERY.md)。可选的外部通信和实卡读写按实际对端验证。板级电平、波形、转换精度及负载安全由项目方负责。支持一款 MCU 不代表其每个外设都已适配或经过实板验证。

## 常用任务

| 我想做什么 | 从这里开始 |
| --- | --- |
| 建立一个带监督的闭环 | [双应用模拟控制](examples/control_loop/README.md) · [六应用温控](examples/comprehensive/README.md) |
| 选择直连、主题、最新值、队列或字节流 | [端口与结构化消息](docs/RECORD_PORTS.md) · [Bus 示例](examples/bus) |
| 读传感器、收串口或使用 DMA | [分步事务](docs/STEPPED_IO.md) · [设备权限](docs/DEVICE_PERMISSIONS.md) · [第三方驱动包](docs/DRIVER_PACKAGES.md) |
| 打开日志、命令和 Shell | [服务指南](docs/SERVICE_GUIDE.md) · [服务模板](examples/services) |
| 支持另一块板或处理器 | [板卡与 CPU 移植](docs/PORTING.md) · [静态检查](docs/PORT_STATIC.md) |
| 分开记录采样、日志和故障 | [存储服务与介质授权](docs/STORAGE.md) · [双实例示例](examples/dual_storage) |
| 检查改动影响和剩余风险 | [增量复查](docs/INCREMENTAL.md) · [已知边界](docs/KNOWN_ISSUES.md) · [安全手册](docs/SAFETY_MANUAL.md) |

## 图形开发工具

打开工程时先看「工程结构」。滚轮缩放，拖空白处平移。每个消息主题在图下方显示为一条 Bus，箭头向下发布、向上订阅。点应用查线程、端口和源码，点连线看通道与容量，在同一张图上点「编辑连接」改路由。切到「驱动与授权」核对包需求和宿主权限。手工编辑根目录 `system.toml` 后，未修改的结构页会自动刷新。详见[追加应用与查看授权](docs/PROJECT_START.md#三用-ssstudio-图形界面新建空工程)。

下图为早期界面，当前版本将主题卡片改为底部 Bus 横条。

[![应用、主题与端口连接](docs/images/project-start-structure.png)](docs/images/project-start-structure.png)

从完整 SDK 根目录运行 `python scripts/prepare-structure.py D:\Projects\MapExamples --verify`，可生成三个独立工程。先看 `PortPair`，F407VE 的两个 Protected 应用通过端口传值，仅驱动所在应用有 TIM2 读权限。`DataChain` 演示 Standard 主题与队列，`CounterGuard` 演示 F407VG 配置的故障隔离。需要 Python 3.11+ 和相应工具链。省略 `--verify` 可先只生成工程并校验配置。使用 `ss new` 单独创建工程时，对支持的模板可加 `--app-folders`。

| 中文 · 浅色 | English · Dark |
|---|---|
| [![SSStudio 浅色界面](docs/images/studio-zh-light.png)](docs/images/studio-zh-light.png) | [![SSStudio in English](docs/images/studio-en-dark.png)](docs/images/studio-en-dark.png) |

[SSStudio](tools/studio/README.md) 与 [VS Code 插件](tools/vscode/README.md) 共用 TypeScript 界面和 CLI。桌面版使用 Windows x64 与 WebView2。右上角可切换中文、英文和蓝色深浅主题。创建工程时可按用途或芯片搜索模板，验证页分开显示本工程的 WCET 声明、双任务样例的实测值和内核基准数据。以下命令从源码构建两种前端。

```powershell
. .\scripts\env.ps1
.\scripts\setup-ui.ps1
.\scripts\build-vscode.ps1
```

输出为 `tools/studio/out/SSStudio.exe` 和 `dist/ssrtos-0.1.0.vsix`。安装验收使用隔离的测试用户目录和工作区。

## 参与开发

请先读[贡献约定](CONTRIBUTING.md)和[第三方依赖](docs/DEPENDENCIES.md)。SSRTOS 自研部分采用 [MIT](LICENSE)，版权行为 `Copyright (c) 2026 SSRTOS Contributors`。允许商用、修改和再分发，请在副本或实质部分保留版权和许可声明。用户自己的应用可自行选择许可，无须公开业务源码。第三方组件保留[各自条款](THIRD_PARTY.md)。修改后请按差异重新验证，原有结论只覆盖记录的版本、配置、制品和条件。见[分发核查表](docs/LICENSE_REVIEW.md)。

[当前进度](docs/STATUS.md) · [维护与历史记录](docs/history/README.md)
