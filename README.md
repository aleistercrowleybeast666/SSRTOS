# SSRTOS

**Static & Stable Real-Time Operating System** · 静态稳定实时操作系统

面向机器人控制、工业设备和多传感器采集的自研 MCU 实时操作系统。内核使用 Rust `no_std`，应用可以使用 C、Rust，或通过 C ABI 混合编程。

[软件保证差距报告](docs/ASSURANCE_GAP.md) · [离线筛选 49 项](docs/ASSURANCE_GAP.html) · [版本验收](docs/REVIEW.md) · [快速开始](#快速开始) · [Windows 工程包](docs/WINDOWS.md) · [示例工程](examples/README.md) · [架构](docs/ARCHITECTURE.md) · [测试报告](docs/TEST_REPORT.md) · [内核体积](docs/FOOTPRINT.md) · [实板周期](docs/PERFORMANCE_HARDWARE.md) · [验证边界](docs/VERIFICATION.md) · [第三方依赖](docs/DEPENDENCIES.md) · [English](docs/QUICKSTART.en.md)

> **V0.1**　通过 system.toml 选择 Standard 或 Protected。两种模式共用构建、复核和烧录命令。报告分别列出制品检查、硬件证据和使用者的时限假设。版本状态由 Git 和维护发布流程管理。

[安全手册](docs/SAFETY_MANUAL.md) · [证据与复现](tests/assurance/README.md) · [贡献与责任](CONTRIBUTING.md)

本仓库的根许可证尚待权利人确定。第三方组件的授权仅适用于对应组件。

## 设计思路

一个控制器可能同时处理采样、状态估计、控制、日志和维护命令。采样希望及时唤醒，控制关心截止时间，日志则可能在存储忙时积压。SSRTOS 把这些工作分成应用，在构建时约定每个应用能占用的资源、可以操作的设备，以及数据沿哪条通道传递。

| 设计选择 | 在工程里如何使用 |
| --- | --- |
| 线程参与调度 | 为采样和控制选择优先级。用通知、信号量或事件唤醒，可按需启用抢占阈值和时间片。 |
| 应用划分资源和故障边界 | 分配独立栈、Flash、RAM 和设备权限。开启 MPU 后，应用在非特权态运行，可由监督应用处理故障和重启。 |
| 端口定义接口，通道决定交付方式 | 控制环读取最新状态，记录器用有界队列保留历史。更改订阅关系只需修改配置。 |
| 静态优先 | 两份 TOML 文件描述硬件与系统。构建器生成代码和分区布局，独立检查器复核映像。Standard 可显式启用配额受限的动态资源。 |
| 时间约束可检查 | 线程和应用分别记账，固定时间窗限制运行资格。分析器区分已有界限和缺失的假设，实测周期单独报告。 |

### 一个可运行的例子

[1 kHz 模拟闭环](examples/control_loop/README.md) 在两个独立 MPU 应用中运行模拟对象和整数 PI 控制器。可以同时观察时间窗、端口和看门狗。[实板对照](docs/CONTROL_LOOP.md)记录了 F407、G474 优化前后的 256 次任务完成。解压工程后可在浏览器打开 `docs/REVIEW.html`，逐轮查看周期数。

运行 `python scripts/check-review.py` 即可在临时目录构建、仿真和复核最小内核、闭环控制和系统服务。只核对归档可追加 `--records-only`。详见[复查步骤](docs/REVIEW.md)和[示例清单](docs/EXAMPLE_RESULTS.md)。

[六应用温控示例](examples/comprehensive/README.md) 生成模拟温度波形。估计器从队列逐个读取样本，控制器只读最新估计值。记录器和控制台订阅同一个发布者，分别使用适合自己的数据通道。示例不驱动外部负载。

```mermaid
flowchart LR
    A["传感器 · C"] -->|采样队列| B["状态估计 · Rust"]
    B -->|最新状态| C["控制计算 · C"]
    C -->|指令队列| D["遥测编码"]
    D -->|定长缓冲| F["控制台与监督"]
    A -->|原始样本| E["记录器"]
    C -->|控制记录| E
    A -->|最新读数| F
    C -->|最新输出| F
```

机器人的编码器采集与控制可沿用这条数据路径。工业节点可以按设备和应用分配权限。资源较少的采集板可从 [Minimal](examples/minimal) 开始，只选需要的内核组件。迁移到具体设备时需要重新确认时钟、引脚、电气条件、负载和最坏执行时间。

## 快速开始

命令行可用 `ss help` 查命令，`ss new --help` 查参数，`ss catalog` 查看模板。`ss help realtime` 说明时限与重放选项。

Windows 参考环境使用 PowerShell 7、Rust 1.90、Arm GNU Toolchain 14.3.Rel1、主机 GCC 和 Python 3.11 以上版本。运行 ARM 仿真另需 QEMU 与 Arm GDB。先把工具加入 PATH，或通过 `SS_TOOLS` 指定工具根目录。环境脚本只作用于当前进程。

```powershell
. .\scripts\env.ps1
rustup target add thumbv7em-none-eabihf
cargo build --locked -p ss-cli -p ss-verify
ss doctor
ss new .\target\my_control components
ss validate .\target\my_control
ss build .\target\my_control
ss verify .\target\my_control
ss test .\target\my_control
ss verify .\target\my_control --simulation
```

首次创建请选一个尚不存在的目录。应用开发主要编辑 [hardware.toml](examples/components/hardware.toml)、[system.toml](examples/components/system.toml) 和应用源码。普通固件、链接布局和报告在 `.ss/build`。仿真产物位于 `.ss/simulation`，禁止烧入开发板。上述命令不会连接调试器。

| 目标 | 入口 |
| --- | --- |
| 开发 C 或 Rust 应用 | [应用开发](docs/APPLICATION_DEVELOPMENT.md) · [公共 API](docs/API.md) · [系统服务实测](docs/SERVICES.md) · [示例索引](examples/README.md) |
| 选择应用内通信方式 | [事件链](docs/EVENTS.md) · [字节流和消息](examples/frames) · [块池交接](docs/BLOCKS.md) · [遥测与 FAT](examples/telemetry) · [SD 单块读取](docs/SD_READ.md) · [读卡上的 FAT 文件](examples/sd_fat) · [组合裁剪](docs/IPC_SIZE.md) · [39 组体积对照](tests/performance/results/size.md) |
| 配置外设或迁移新板 | [配置文件](docs/CONFIGURATION.md) · [驱动](docs/DRIVER_DEVELOPMENT.md) · [导入驱动包](docs/DRIVER_PACKAGES.md) · [移植](docs/PORTING.md) |
| 检查权限和时限 | [Protected](docs/PROTECTED.md) · [响应实测](docs/LATENCY.md) · [后台服务与控制](docs/SERVICE_LOAD.md) · [实时性证明](docs/REALTIME.md) · [架构条件](docs/ARCHITECTURE_TIMING.md) · [架构轨迹](docs/SCHEDULER_TRACES.md) · [固件调度记录](docs/DISPATCH.md) · [验证说明](docs/VERIFICATION.md) |
| 复现实验 | [线程和故障快照](docs/INSPECTION.md) · [台架脚本](tests/hardware/README.md) · [实板性能](docs/PERFORMANCE_HARDWARE.md) · [仿真路径](docs/QEMU_METRICS.md) · [已知问题](docs/KNOWN_ISSUES.md) |

## 当前验证范围

| 平台 | 已有证据 |
| --- | --- |
| STM32F407VET6 · Cortex-M4F | 实板抢占、浮点上下文、基础 IPC、MPU 异常、预算耗尽和应用恢复。I²C2 关屏命令获应答，CAN1 静默回环和 USART2 DMA 已测。 |
| STM32G474RCT6 · Cortex-M4F | 实板抢占、浮点、IPC、MPU 故障与恢复、FDCAN 内部回环、ADC1、TIM1 和 USART2 DMA。 |
| STM32H743ZIT6 · Cortex-M7 | 实板抢占、浮点、IPC、MPU 故障与恢复、FDCAN 内部回环、ADC3、TIM1、带缓存 DMA 和 QUADSPI 闪存识别。 |
| Cortex-M0、M0+ | Thumb-1 固件，C 与 Rust 示例。microbit 仿真，M0+ 使用 M0 指令集代理。 |
| Cortex-M33、M55 | MPS2 AN505 和 MPS3 AN547 仿真。已检查线程栈下限、标量浮点上下文和周期任务。 |
| M1、M23、M35P、M52、M85 | 目标编译与兼容内核代理运行。[配置与限制](docs/PORTING.md)和[逐项记录](tests/performance/results/cortex-m.json)。 |
| STM32F103C8T6 · Cortex-M3 | [外设寄存器模型和交叉构建](docs/F103.md)，QEMU 只用于处理器路径。尚无该型号实板记录。 |
| Cortex-R5、R52、RV32、RV64 | [处理器实验](tests/architecture)用 500 Hz 中断运行同一调度器。每个模型 1,024 个节拍的记录与 Lean 分区模型一致。 |
| RISC-V 与 Xtensa | 实验性移植和 [多核模型](docs/MULTICORE.md)。具体支持项按各自仿真记录查看。 |

[实板验收报告](docs/TEST_REPORT.md)链接每项测试的原始数据。三块板都重放了 1,024 个实板节拍的[分区调度](docs/DISPATCH.md)和[双任务实测](docs/JOB_MEASUREMENTS.md)。F407、G474 的[长期观测](docs/SOAK.md)覆盖 12 小时。H743 首轮出现一次计数回退，已[单独复测](docs/ENDURANCE.md)。

串口发送提交与主机收帧分别记录，F407 和 H743 的外部串口链路尚未证实。周期样本不能给出 WCET。Lean 检查数学模型和配置命题，尚未覆盖完整 Rust、汇编和编译器生成的机器码。

## 图形开发工具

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

## 测试与项目记录

如需复核线程时限，运行 `ss realtime examples/realtime --strict --require-latency`。加 `--matrix` 可在同一作业模型下比较 [16 组架构假设](docs/ARCHITECTURE_TARGETS.md)，覆盖 Cortex-M、Cortex-R、RV32 和 RV64。该检查不声明这些架构均已移植或通过实板验收。

主机测试使用 `cargo test --workspace --locked`。包含交叉构建、QEMU、Lean 和示例在内的回归入口为 `python scripts/check.py`，需提前准备全部目标工具链。实板测试独立执行，具体约束见[安全手册](docs/SAFETY_MANUAL.md)。

[阶段记录](docs/STATUS.md) · [路线图](docs/ROADMAP.md) · [技术决策](docs/DECISIONS.md)
