# SSRTOS 工程验收与复用记录

[分项矩阵](MATRIX.md) · [双向追踪及短测](TRACEABILITY.md) · [三板制品](BOARD_CHANGES.md) · [系统调用、任务和资源](MEASUREMENTS.md) · [保护和故障](PROTECTED_RUNS.md) · [覆盖和复杂度](QUALITY.md) · [安全手册](../SAFETY_MANUAL.md)

## v0.1.0-alpha.1 的适用修订

**本次结论只针对明确列出的操作系统能力。** 当前 SDK 输入为 `7d259cd3d916`，含 282 个受核对的运行时与构建输入。分发包的完整 Git 修订、平台、配置与制品分别核对。先查[当前矩阵](MATRIX.md)、[性能手册](../PERFORMANCE.md)、[差异索引](../../tests/alpha/results/impact.json)及[发布说明](../ALPHA_RELEASE.md)。历史 94 项、重分范围前后的编号、全部原始拒绝和重测分别保留。

| 复用层 | 当前可审核的证据 | 需要重新验证的变化 |
|---|---|---|
| 公共内核 | [冻结范围](../../tests/acceptance/scope.py)、[主机重验](../../tests/alpha/results/host-current.json)、[回绕与压力](ALPHA_BOUNDARY.md)。调度、IPC、MPU 强制路径及配置证明延续原要求 | 实现、调用约定、优化、静态资源、锁、异常路径或预算规则改变 |
| CPU | [指令审查](../../tests/alpha/results/objects.json)、[移植静态检查](../../tests/alpha/results/ports.json)、[八项时序](ALPHA_TIMING.md)。M4/M7 有对应样本 | CPU、异常、浮点上下文、内存屏障、缓存、指令集、编译或链接方式变化。M3 参考构建不能继承 M4 的实测 |
| MCU 与板 | [重建](../../tests/alpha/results/rebuild.json)涵盖 142 份配置。101 份满足逐项兼容检查，另 41 份有[重新烧写与读回](../../tests/alpha/results/retest.json)。不以同名、同尺寸或同一 Git 分支作替代 | 料号、容量、PLL、等待周期、存储布局、向量或外设路由变化。三板以本轮镜像为准，历史资源表只用于对比 |
| 官方驱动 | [授权与恢复](DEVICE_RECOVERY.md)、[DMA](../../tests/alpha/results/retest.json)、[异步存储](../STORAGE.md)。只核对实际使用的方向、所有者和设备配置 | 新控制器、缓存策略、DMA 方向、设备协议、释放条件、恢复或时限承诺。第三方后端留在应用分区并单独核查 |

[主机与工具](../../tests/alpha/README.md)按改动范围复用旧批次。最新的 14 条受影响检查、43 个目标模板、38 组仿真及 5 个实物专用拒绝分别核对。安装后桌面两端测试止于 CLI 烧录计划，三板真实烧录和 HSI 读回由同一安装包的 CLI 执行。完整套件的最终摘要以本地 `release.json` 为准。复核方法见 [Alpha 记录](../../tests/alpha/README.md)。

### 变更前的证据链

原批次以 `7505178dc755` 为变更起点。运行时 SDK 从 [`7ead4a02410e` 的 269 项输入](../../tests/acceptance/validation/reference-builds.json)更新至 [`1a7123b11afa`](../../tests/acceptance/validation/device-revision.json)。17 项输入改变，完整的 SDK 输入散列以差异记录为准。之后的验收、编辑器和文档更改单独追踪。交付包自身以解压后 `manifest.json` 的完整 Git 修订和文件摘要为准。`0.1.0` 或同一文件名不能唯一确定制品。

## 如何决定能否采用

| 需要的能力 | 当前判定 | 可用范围和会改变决策的条件 |
| --- | --- | --- |
| 共同参考功能 | PASS | Standard 的 23 项。参考工程的启动、调度、IPC、权限、开发和静态时钟流程 |
| 共同参考功能和保护 | PASS | Protected 的 52 项含上述 23 项。仅限三板、相应布局和已列出的保护机制 |
| Protected 加内部串口、TX DMA、内部 ADC、跨板演示、异步存储与诊断 | PASS | 选 A23 A24 A25 A52 A53 A54 B11 D12 共 66 项。A24 的三板恢复记录关闭 D-cache。开缓存的 H743 另选 B49。存储走独占所有者及定长端口。实际外接介质和线路另验 |
| H743 开 D-cache，撤销 USART2 TX DMA 并重启 | PASS | [B49](DEVICE_RECOVERY.md)。HSI 64 MHz，DMA1 Stream 0，两应用。故障撤销、暂停恢复、带回执停止、强制重启及第 4 代复用。其他通道及 RX 未测 |
| Protected 选 A20、A26、A27 | PASS | [B13e、B13f、B13g](DEVICE_RECOVERY.md)。独占内部比较器和静默回环有三板故障复验。GPIO 以主机适配器验证同步写和撤销边界，停止不隐式改写引脚 |
| Protected 存储 | 部分已验证 | RAM 双所有者、日志、隔离、配置及回压有记录。A29、A30 的 Protected 组合带入 B13h，尚缺各物理介质的完整验证 |
| 通用 SPI/I²C 组合读写对端、UART/CAN 对端、SD 实卡 | UNKNOWN | 仅声明 A22c、A28 或 A30 才需要相应外部设备。现有屏幕、NOR、内部回环和 RAM 介质不替代这些独立声明 |
| 示例中 4 ms 作为硬件时限 | UNKNOWN | C12。模型算式成立，实际干扰及最低频率等假设缺证 |
| 工作区 Rust 格式和静态检查 | PASS | D07。9 项排版或模块顺序差异已修复，当前源码通过格式、全功能 Clippy 和工作区测试 |
| 认证、产品算法、最终负载与环境 | N/A | 具体项目自行定义边界、风险及批准程序 |

`python tests/acceptance/scope.py --assess Protected` 只检查上述共同参考范围。使用 `--include` 声明额外的能力和约束。命令接受的是需求编号，不会从用户程序自动读取任务时限，也不能认定任意用户工程满足参考条件。判据、拒绝条件和原始 94 项对应关系见[矩阵](MATRIX.md)。选择失败或缺少证据的必要项时退出非零。P24、P25 的实测及预算机制保留，C02、C04、C07 和 D04 作为研究扩展，不计入五类汇总。

## 变更前的实板和制品

下面的数量、样本和问题描述保留原 SDK 条件。Alpha 的变化优先查本文开头与[增量结果](../../tests/alpha/README.md)，下文的“本轮”指历史批次。

本轮对照表固定 137 个工况，含 86 个 Standard 和 51 个 Protected。原 104 个工况中 102 个重测，两个 M4 compact 对比输入、配置、工具、命令及镜像后复用。另有 33 个新工况。补做 H743 缓存对照时，关指令缓存复测已有配置，开指令缓存新增一个配置。主表仍为 137 行，另有 1 个 I-cache 对照和 1 个 [H743 开缓存恢复](DEVICE_RECOVERY.md)配置。加入三份独占控制器恢复测试后共 142 种配置，87 份 Standard、55 份 Protected。每行 PASS 限于该用例定义的检查，不覆盖表外承诺。

本次控制器修复后，[重建](../../tests/acceptance/validation/device-builds.json)先前的 139 项。125 项核对到相同的 ELF、HEX、BIN、有效参数、配置、资源和工具。12 项使用独占内部比较器，另有两份 F407 串口加 SPI 镜像各改变一个 BIN 字节，均为 `driver.rs` 的位置表行号 253→249。14 项均按新 ELF [重烧、核对并观测](../../tests/acceptance/validation/device-reruns.json)。原 104 个工况中 102 项重测是相对于上轮总基线的累计值，本次没有重烧 102 项。结束时三板均恢复到 [Standard HSI 核心示例](../../tests/acceptance/validation/device-observations.json)，依次推进 421、313、420 轮，CFSR 均为零。

### 驱动验收要看什么

移植要求按实际声明的 CPU、平台与设备能力分层。芯片部分功能有限制仍可移植。对已启用设备检查请求参数、授权、返回结果、错误清理、超时和重新使用。应用停止和重启按设备的独占或共享契约另验，不以通用拉低引脚作为成功条件。短时功能验证不要求示波器、长时间运行或精度标定。电平、波形、模拟量精度、外部负载安全和环境由具体项目负责。未接对端的组合通信不能宣称已在实物上跑通。

| 目标 | 主表 Standard / Protected | HSI 与 PLL 标称 CPU MHz | boot 的 Flash / RAM B | Protected 多板演示 Flash / RAM B | 接线与限制 |
| --- | ---: | --- | ---: | ---: | --- |
| F407VET6 | 26 / 17 | 16 / 96 | 5,728 / 5,544 | 75,598 / 50,968 | I²C2 PB10/PB11，0x3C 共 1,060 字节应答。低亮短帧后收到关屏命令应答，视觉效果无人确认 |
| G474RCT6 | 24 / 17 | 16 / 80 | 5,808 / 5,544 | 75,678 / 50,968 | 有线 SWD。按 RC 的 256 KiB 定容，512 KiB 读数仅归档，无外部对端，未修改 ESP32-S3 |
| H743ZIT6 | 36 / 17 | 64 / 128 | 6,028 / 5,544 | 77,310 / 50,968 | 板载 8 MiB NOR 的读取、写回及重挂载。供电与调试接触可靠性没有独立仪表记录 |

字节数取实际编程内容和已加载或预留内存。boot 与多应用配置不代表最小值或所有工程开销。三板只写内部 Flash 首 128 KiB。未修改保护选项。每次按型号、指定的有线 CMSIS-DAP、内核与芯片标识、实际加载段、配置、ELF 和读回核对。实物封装及断开负载依赖操作者确认。公开台架记录不含探针序号，需按台架另存标识与板卡映射。

- [跨板演示](../../tests/acceptance/validation/multiboard.json)使用同一套应用，硬件配置分别编译。检查两应用端口、存储应答、日志与故障流。溢出、超时和拒绝的主机注入不能替代真实介质的时序。
- [F407 RAM 介质](../../tests/acceptance/validation/media.json)分别使用 FatFs 和 littlefs。每个 23 轮，11 次写与 12 次读。另用 QEMU 和主机替身检查。无 TF 卡实物结论。
- [H743 普通示例](../../tests/acceptance/validation/storage_demo.json)只读。单扇区台架在 `0x7000` 完成 [16 字节写入、重置、读回与清空](../../tests/acceptance/validation/nor-scratch.json)。随后确认 `0x6000–0x7FFF` 为空，单独的 [littlefs 台架](../../tests/acceptance/validation/nor-littlefs.json)只使用这两个扇区，13 次编程，另换只读镜像挂载和读回 8 字节，按已知内容再次校验后擦除两个扇区，最后确认空白。没有全片擦除、断电注入、磨损及其他型号保证。
- [三板非停核短测](TRACEABILITY.md)分别跨 1,814、1,811、1,805 秒。每板 6 对读数来自各自稳定不变的 Standard 核心镜像。观察结束后才切换 H743 缓存工况。没有用间隔采样替代连续追踪，没有拼接旧数据。

## 原记录中八项时序的工程解释

Alpha 补测与条件余量以[新报告](ALPHA_TIMING.md)为准。

按 F407、G474、H743 排列。Standard 的 benchmark 为 HSI、1 kHz、MPU、四应用五线程、优化 s、LTO 关闭，各 32 个值。Protected 为 O0、禁 LTO、独立计费器，汇总 24 组保护实验，15 组带有各 512 段轨迹。两种配置采样点、开销和单位不同。[Standard 原始计数](../../tests/acceptance/validation/cycles.json)和[Protected 分组表](PROTECTED_RUNS.md)分别给出原始条件。

| 需求 | 具体实验所见 | 不能由此保证的部分 |
| --- | --- | --- |
| 上下文切换 | Standard switch 6,365 / 6,709 / 10,055 CPU 周期。Rust 保存状态至选择下一上下文，含可能的恢复和 MPU 子区间 | 完整异常进出、最不利的浮点及存储状态 |
| 中断响应 | Protected 的 io_trace 外设 IRQ 处理区间 5,084 / 5,392 / 15,781 个 TIM5 计数。Standard 记录 SysTick 相位 | 外部电气事件至 ISR 首条指令、整周期积压和全部嵌套 |
| 最大不可抢占时间 | lock_trace 的故障处理打点 29,037 / 30,658 / 79,494 个 TIM5 计数。另按 SVC、PendSV、SysTick 和外设分类 | 全体屏蔽路径、起止边缘、总线与外设最长等待 |
| IPC 延迟 | Standard latency 从发送前至接收线程恢复 616 / 677 / 1,495 周期，各 256 轮。benchmark 队列发送成功分派体 319 / 376 / 990 周期 | 任意排队、资源竞争、前序阻塞和端到端传输 |
| 预算停止 | Protected 结算超额在 HSI 为 2,272 / 1,691 / 6,085 个计数，PLL 为 1,594 / 886 / 3,682。按 PLL 计数频率折算 33.208 / 22.150 / 57.531 μs | 超额是到结算的样本，包含处理开销，不能等同用户多执行时间或 T+Δ 的严格界 |
| 时间窗口误差 | Standard partition 的活动间隔偏差 3 / 2 / 11 周期。Protected lock_trace 相邻帧首次分派间隔误差 13,005 / 13,836 / 35,803 个 TIM5 计数 | 相邻首次分派受就绪状态影响，未直接捕获每个物理窗口边沿 |
| 故障恢复 | lock_trace 每板一次故障。故障结算至恢复线程首次分派 3,860,584 / 3,826,975 / 15,824,459 个计数，含停用、明确重启和等窗 | 现场发生到处理入口、不同应用重建长度、外设恢复和完整故障集合 |
| CPU 供应 | 教学配置枚举全部起始相位后得到条件净供应 8 / 10 tick，需求 4 / 10，余量 4 / 0 | 取决于任务成本、阻塞、抖动和干扰。没有任意程序与板卡的最低供应证明 |

`thread_id` 成功分派体的三板峰值为 29 / 36 / 96 周期，`mutex_lock` 为 641 / 711 / 1,878。实际持锁实验另检查 7 tick 超时及恢复后的所有权。后台校验运行时，1 kHz service_load 的 tick 入口至选择线程样本最高为 1,405 / 1,593 / 3,865 周期，每板 256 次释放，记录漏期 0。各打点区间有重叠，不能把峰值直接相加。

[调度分析](MEASUREMENTS.md)以 500 Hz、40 tick 同步帧、无额外抖动和自挂起为假设。窗口为 [0,8)、[18,28)、[35,39)。任务执行假设上限 3、6 tick，单次阻塞 1 tick，每个涉及的帧预留 IRQ 和调度各 1 tick，至多两个帧。30、32 tick 时限内的最小毛供应为 12、14 tick，扣除 4 后可满足假设需求。第二项余量为零，提高成本、阻塞或干扰后必须重新计算。模型在 M4 最低 15 MHz、M7 最低 60 MHz 等假设下给出 Standard 停止的条件保守界 3,673,267 / 3,673,267 / 3,673,317 ns。硬件并未证明全部输入前提，4 ms 实际保证为 UNKNOWN。

**阅读数字时区分四种结论。** 工程评估检查代表性和缺口。样本峰值只描述列出的样本。保守分析界必须列明输入、适用域与推导。形式化定理只覆盖所述模型和假设。任何将超时或最低供应写入产品承诺的变更，都要给出能覆盖相应实际路径、环境和干扰的证据。

### 已有模型对当前记录的复核

[复核记录](../../tests/acceptance/validation/accounts-device.json)使用 Lean 4.19.0 和未改动的 [SS.Trace](../../tests/acceptance/SSTrace.lean)。三板各取 HSI 和 PLL 预算、互斥、串口事务、ADC 五种负载，均为 Protected。15 组共 7,680 个分派区间，按归属同时计入线程与应用，生成 1,443 个线程和 1,237 个应用的账户周期片段，2,680 个片段均核对成功，15 个错误对照全部拒绝。本次用 `--prove --reuse` 同样的增量规则实际重证 4 组共 770 个片段。其余 11 组的 ELF、轨迹摘要、计费频率、投影和证明源码与[原记录](../../tests/acceptance/validation/accounts-current.json)相同，证明依赖和 Lean 版本相符。末段可能只是该周期的前缀。`python tests/acceptance/accounts.py --check` 核对输入，`--prove` 实际重跑。

[主机重建](../../tests/acceptance/accounts.py)独立检查所有者、先后顺序、周期归属、配置和累计值，采用对应的预算计时器频率。Lean 核对该投影的计数回绕、授予额度、进位、耗尽标志与余额，使用该组实际观察到的超额检查已发生区间。这个超额取自样本本身，不能由此推出未来延迟或硬件界。定理不覆盖投影程序、传感器或时钟误差、计数器外部行为、汇编或最终机器码。该项单独记录在 D03，普通验收无须重跑片段证明。

## H743 指令缓存对照

[配对数据](../../tests/acceptance/validation/icache.json)由同一板和同一 SDK 构建，工程输入只有 hardware.toml 的 `icache = true` 不同。两个镜像用 HSI 64 MHz、主 SRAM、关闭 D-cache。开 I-cache 先测，关 I-cache 后测。现有 cycles 输出没有 CCR 字段，首次附加检查缺字段中止，保留完整计数。随即在相应镜像仍运行时，另用[配对读取](../../tests/acceptance/cache_pair.py)暂停、读回每个加载段、完成标志、全部 448 个计数和 SCB_CCR，再恢复。两次的 SSC1 表摘要分别与该镜像原采样相同。

| 条件 | 关 | 开 |
| --- | ---: | ---: |
| SCB_CCR | `0x40200` | `0x60200` |
| ELF 前缀 | `fbd4c1b093e7` | `030da1b49627` |
| Flash B | 25,961 | 26,025 |
| 加载或预留 RAM B | 61,120 | 61,120 |
| switch 中位数 / 最大周期 | 2,863 / 10,056 | 1,660 / 6,388 |
| queue_send 最大周期 | 990 | 504 |
| restart 最大周期 | 11,093 | 6,996 |
| tick_body 最大周期 | 2,051 | 948 |

该对照描述切换配置后观察到的差异。指令布局、首次取指和打断相位也可能一起改变。较早[回归表](MEASUREMENTS.md)中同一关缓存 ELF 的 switch 为 10,055、restart 为 11,092，保留原值。没有穷举缓存状态、分支预测、Flash 等待、AXI 仲裁、DMA 并发、ITCM/DTCM/外存布局和总线竞争。将来若声明硬上界，应先固定芯片修订、电压与温度、时钟、链接位置、缓存维护协议、可达中断嵌套与最大并发，再研究这些额外义务。

## G474 可选研究记录

现有模型保留。这是 C07 的基准输入及缺口，本轮没有扩展微架构数学模型。实际板卡 STM32G474RCT6，CPUID `410fc241`、IDCODE `20036469`，修订字段 `0x2003`。只记录字段值，不推测产品批次。完整时钟、命令和编译器摘要见[构建表](../../tests/acceptance/validation/reference-builds.json)的 `g474rc-quota` 和 `g474rc-quota-pll`，[首次采样及复读](../../tests/acceptance/validation/clock-m4.json)使用 `-hsi` 和 `-pll` 后缀。

| 已核对条件 | HSI | PLL_HSI |
| --- | --- | --- |
| SYSCLK / HCLK / SysTick，MHz | 16 / 16 / 16 | 80 / 80 / 80 |
| PCLK1 / PCLK2 / TIM5，MHz | 16 / 16 / 16 | 20 / 40 / 40 |
| 500 Hz 每 tick 的 TIM5 计数 | 32,000 | 80,000 |
| 电源和 Flash | 复位路径，未单独抓 ACR | M=4，N=40，R=2，电压档 1，3 等待周期 |
| Flash B / RAM B | 57,798 / 83,496 | 58,662 / 83,496 |
| 结算超额样本最大值 | 1,691 计数 | 886 计数 |
| ELF SHA-256 | `0983a61dad50cd6c930e08cbbdc0d32e43a5b525ee4906d64ca90b9d4a102eb3` | `33c694a0e45125ebad7a27edcba34b8468c31b7730120c8f2c7e5327e5a957ce` |

PLL 读回两次均为 RCC_CFGR `0x250f`、PLLCFGR `0x01002832`、FLASH_ACR `0x40603`。按 [ST RM0440 的 FLASH_ACR 位定义](https://www.st.com/resource/en/reference_manual/dm00355726-stm32g4-series-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=130)解码，Flash 接口指令及数据缓存使能，预取位关闭。这里的加速器状态不等同于 Cortex-M7 内核缓存，未确定每次访问是否命中。HSI 的 ACR 不从 PLL 读数推断。

- **执行环境**　独立应用 pair、spinner、supervisor，共 4 线程，Protected O0、禁 LTO、hard-float。Flash 从 `0x08000000` 起限 128 KiB。主 SRAM 从 `0x20000000` 起限 96 KiB，分区共 49,152 B，MSP 16,384 B。SSBT1 缓冲 16,480 B。各区域有包含关系，不重复相加。未把代码移入 CCM。
- **软件路径**　检查 102 个外部 IRQ 向量槽、TIM5_CH1 IRQ50 和相应编译宏，另有 SysTick、SVC、PendSV 与异常入口。未配置应用 DMA 或其他片内设备。每个镜像有 138 个配置定理和 165 条选定指令检查，不能据此确定循环数以外的完整取指和异常延迟。
- **硬件义务**　需要给出 Flash 行填充、RAM 和总线最长等待、写缓冲排空、异常进入与退出、屏蔽和嵌套、时钟最慢偏差及调试影响的适用上界。改变缓存、DMA、IRQ 或链接位置后重新建立条件。没有经验证的最长访问时间组合，条件物理上界和应用 WCET 均为 UNKNOWN。

## 逐设备撤销和失效后状态

[ARM 调用路径](../../arch/arm/driver.rs)与[驱动路径说明](../DRIVER_TIMING.md)约束官方片内后端。普通应用和社区包不因此获得特权。暂停保留上下文和资源，已发出的动作可能继续。停止或重建时，按设备撤销受管理事务。无法核实释放时禁止复用，管理错误可能上升为内核停止，集成方必须有独立失效处置。

| 设备 | 核对的成功或拒绝条件 | 外部条件和剩余缺口 |
| --- | --- | --- |
| USART2 TX DMA | 内核暂存与票据，关闭请求并确认通道、状态和挂起位，失败保持租约。主机检查 IRQ、超时、撤销顺序，三板分别检查暂停、故障和第 4 代重新取得 | 缓冲可复用不表示线末位发完。H743 Standard 的缓存行检查与 Protected 的独立开缓存复验分别留档。后者核对两条缓存行、故障时 DMA 仍在途、撤销后通道空闲和跨代回执 |
| 分步 SPI/I²C | 使用本地控制器复位与片选确认。错误时保留占用，旧票据和非所有者不可继续事务。见[控制器测试](../../platform/stm32/src/bus/tests.rs)和[驱动测试](../../driver/src/bus/tests.rs) | 本地锁存和复位不能撤销已发命令。外部总线长时间被拉低、从机不释放时需要板级措施 |
| UART | [接收队列](../../driver/src/uart.rs)先关接收再清队列，重启不继承旧数据或错误。空读、溢出、线路错误和发收并存有主机用例 | 片内实测不证明外部连线、对端缓存或最后一位 |
| ADC 单次转换 | [采样器](../../driver/src/adc.rs)撤销原归属，晚到数据丢弃，排空前不向新请求发放。超时票据按线程区分，重启清理旧代 | 未强制物理转换瞬停。限无 DMA、无外部触发的寄存器式单次转换。F407 的在线观察问题独立跟踪 |
| 独占 TIM 与 bxCAN/FDCAN | 三板[片内比较和静默回环恢复](DEVICE_RECOVERY.md)。故障现场、暂停保留、停止清理、第 4 代收发、旧帧和旧标志复验 | 限内部模式。共享设备、外部传输、其他通道的中断及必须满足的恢复时限需单独处理 |
| Protected SDIO、SDMMC1、QUADSPI（Alpha 新增） | 单所有者、明确范围、PIO 分步、旧请求失效、撤销不明隔离。H743 第 7 扇区有[非空接收 FIFO 故障重启](../../tests/alpha/results/nor-revoke.json) | [B13h](../STORAGE.md) 仍 UNKNOWN。不能转用给写、擦除、DMA 或实际 TF 卡 |
| 同步 GPIO | 同一应用两个线程停用，停止和重启不写寄存器，其他应用无权写入。主机测试使用真实适配器和三种寄存器模型 | 不保证停止时端口的外部状态，不隐式把控制权转给其他应用 |
| SDIO、SDMMC1、QUADSPI | 当前 Protected 不接受这些后端。H743 的介质示例和擦写台架为 Standard | 未提供通用跨代写入回滚、掉电或物理安全状态保证 |

## 工程问题和复验

运行操作失败时保留失败记录，无法解释的样本不进入性能统计。有效失败必须追到修正与复验，不能用多次成功投票覆盖。相同制品、不同读取方式的结论只适用于对应读取方式。

| 记录 | 状态与影响 | 原因及本轮处置 | 再验或关闭条件 |
| --- | --- | --- | --- |
| [H7-TIM1-1](../../tests/acceptance/validation/clock-incidents.json) | 已修复。H743 PLL 配合片内定时器启动失败两次 | 平台启用外设时仍检查复位 HSI，出现 `0x801`。修订 `010c7eb` 按静态时钟表复核。内核计费不变 | [新 ELF `9184e813a02a`](../../tests/acceptance/validation/clock-m7.json)，LOAD 127999，定时器推进 132 轮。另有错误寄存器主机拒绝测试 |
| [F4-ADC-OBS-1](../../tests/acceptance/validation/adc-incidents.json) | 开放。窗口运行中在线读失败两次，另一次暂停读未提交 | 重复值 `0x080001d1`，一次 23 个字中 19 个相同，无法解码。未定位是链路、时钟或软件原因 | 同一镜像暂停读取三次有进展。[D17](../../tests/acceptance/checkpoints/D17.json)仍保留。需稳定供电、第二观察路径及完整错误帧，禁止据此把在线采样判为成功 |
| [独占 TIM 和 CAN](DEVICE_RECOVERY.md) | 已修复，三板同样的故障对照 | 同步调用已经返回，计数器和接收队列仍有状态，原撤销入口未清除。第 5 轮复现 0x3003f | 增加按独占授权清理、状态读回和失败中止复用。第 4 代两组末轮依次为 31→45、31→45、128→147 |
| [H743 B49 首轮用例](DEVICE_RECOVERY.md) | 已修复，限测试程序，第 7 轮无进展 | 把第二条连接的成功位 2 当作投递数量 1 | 修正回执位图判据，重新构建。两次实机观察均有正常和超时进展，未修改被测驱动 |
| [H743 长测](../../tests/performance/results/soak-gaps.json) | 开放。旧 hour10 至 hour11 回退 | 原因未知。供电、复位及调试接触均无同期独立证据 | 分段保存。下一次加外部供电记录和复位原因留存，本轮 30 分钟进展不能关闭 |
| [H7-SWD-1](../../tests/acceptance/validation/clock-incidents.json)、[H7-ADC-OBS、H7-ADCWIN-OBS](../../tests/acceptance/validation/board-incidents.json)、[io_trace](../../tests/acceptance/validation/guard-incidents.json) | 开放。第二次暂停失败，样本无效 | 调试器同时报告 M7 erratum 3092511 处理，ADC 两次记录 PC `0x08001906`、`0x080040be`。无因果证明 | 各自重读原 ELF 成功。必须复现并区别调试链路和设备故障，不能归为长测计数回退的根因 |
| [G474 事务发布](../../tests/acceptance/validation/guard-incidents.json) | 三次拒收，保护用例复验通过 | records 一次、adc_trace 两次读到未提交标志。拒收符合协议，没有把半帧当成功 | 原记录保留，同一镜像重新读到完整提交。对持续无法提交应另开故障 |
| [F4-DMA-OBS](../../tests/acceptance/validation/board-incidents.json) | 采集操作已更正 | 给要求不停核的 DMA 工况传入停核选项，工具 SS721 拒绝 | 未重烧，按正确模式取得快照。没有将原操作当成 DMA 故障 |
| [H7-QSPI-1](../../tests/acceptance/validation/nor-incidents.json) | 台架读流程已修复 | 快读完成后缺少 BUSY 与 FIFO 排空确认，见 SS_BUSY。未同步捕捉 BUSY 电平 | 加有限等待。先只读 131,072 B，再用指定区域扫描和独立复位读回复核。无全片写入 |
| [HOST-AN500-1](../../tests/acceptance/validation/simulation-incidents.json) | 已修复。latency 和 compact 的 QEMU 主机等待到期 | 原主机预算 20 秒短于实测 31.526、30.668 秒。检查脚本、仿真 ELF 相同，改 60 秒 | 重试 27.82、34.268 秒通过。这些是主机墙钟，未调整目标截止时间 |
| [CLI 命令清单](../../tests/acceptance/validation/engineering-host.json) | 已修复 | 新增命令后检查器仍按旧清单核对。保留 1 次 FAIL，按实有命令复查 | 旧批次 96 次执行，95 次 PASS。加入[设备复验](../../tests/acceptance/validation/device-host.json)后共 124 次，123 次 PASS，按命令取最新共 93 个 PASS。此前失败仍保留 |
| [界面和扩展](../../tests/acceptance/validation/editor-current.json) | 已修复 | 旧测试重复创建 drivers 目录。打包索引缺 7 个 C 应用库函数描述，补齐文档并核对精确名单 | 新目录构建和真实扩展宿主复测。WebView2 15 个操作，VS Code 23 个命令，225 个 C 和 Rust 签名。外部适配器只预演 |
| [F407 连续性比例](../../tests/acceptance/validation/continuity.json) | 新短测的比较基准已更正 | 旧镜像 4 tick 比例与本次 3 tick 不符，不能直接沿用。没有修改历史判据 | 与先于本轮的 D19a 对照，同镜像后续样本保持一致。每次换负载均须评估该比例 |
| [D07](../../tests/acceptance/validation/style-current.json) | 已修复，旧版 FAIL 保留 | 9 个排版或模块排序差异，其中一项在 STM32 平台。按复核过的补丁在 `259b37d` 修复，之后 CLI 生成条件另有功能更改 | [当前工作区](../../tests/acceptance/validation/device-host.json)通过 cargo fmt、Clippy 和 272 个 Rust 测试。按新输入重建并核查受影响制品 |
| [历史 F44](FUNCTIONS.md#f44)、[P43](PROTECTION.md#p43) | 历史 FAIL 保留 | 绝对目录影响原始命令摘要。平台部分函数超出建议值 15 | D01 按有效输入及最终制品对比。D06 交付超限清单及影响分析，未宣称函数均在阈值内 |

### F407 在线读取补测

[原始读数和判定](../../tests/acceptance/validation/adc-readback.json)使用原 F4-ADC-OBS-1 的同一份 Protected ELF `1313c35646fa`，内部基准通道、无外接引脚。重新编程后按加载段核对。先尝试暂停取样遇到未提交的第 258 轮。采集程序第一次在线循环缺递增语句而中止，两次均未计入下表。修正主机循环后，按在线 500、在线 2,000、暂停 500、暂停 2,000 kHz 顺序对照。中间用原命令停核获得第 961 到 986 轮的有效进展。无中间换镜像。

| SWD 设置 | 单份可解码 / 总读数 | `failure` 字段为 `0x080001d1` | RCC 也读到该值 | 同一采集两处均出现 | 原整组判定 |
| --- | ---: | ---: | ---: | ---: | --- |
| 在线 500 kHz | 1 / 16 | 12 | 9 | 7 | 拒收 |
| 在线 2,000 kHz | 1 / 16 | 9 | 10 | 7 | 拒收 |
| 暂停 500 kHz | 16 / 16 | 0 | 0 | 0 | 两个停止点，1,293 → 1,298 轮 |
| 暂停 2,000 kHz | 16 / 16 | 0 | 0 | 0 | 两个停止点，1,423 → 1,428 轮 |

每组两段，间隔请求 427 ms。每段分别交错四次 32 位和四次 16 位读，统一还原为 23 个 32 位字，前后另读提交字。暂停情况下，同一停止点的八个副本不能当作八轮独立试验。在线每段按位宽分组，八组均被原判据拒绝。`0x080001d1` 与该 ELF 的 `ss_kernel_thread_exit` 符号值相同。在独立读 `RCC_AHB1LPENR` 时也多次出现，暂停时均为 `0x7e6791ff`。全部对照读的初始栈地址、CPUID、DBGMCU_CR、CFSR 一致。位含义参考 [ST RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=252) 和[低功耗调试条件](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=1706)。

各寄存器按顺序读取，时刻不完全相同。读到的值相同不能证明 CPU 执行过退出路径，不能确定芯片、睡眠、总线、探针或软件中的哪一环引入异常。C09 保留 UNKNOWN，在线采集操作为 FAIL。临时使用完整停核快照核对功能，不能用它证明连续时序。下一步在另一台架同步观测供电、复位、调试链路及独立运行计数。结束时恢复 Standard 核心镜像 `9e4589735b84`，随后在线推进 442 轮，这段不拼入先前短测。

[控制器修订后的再次核对](../../tests/acceptance/validation/device-observations.json)仍拒收一次在线读取，23 个字中 20 个都是 `0x080001d1`，包括魔数、版本、首尾与前后标记。另一次停核落在第 549 轮，提交标记两次均为零。两次均为 SS721，均不计入进展。同一 ELF 在三个已提交的暂停采样区间分别推进 16、17、16 轮。记录支持 A25 的片内转换、超时与授权检查。运行中观察的原因仍未确定。

## 质量与复用判断

[工具快照](../../tests/acceptance/validation/tools-current.json)给出采样后的 17 个可执行文件版本和摘要，包含 rustc 1.90.0、Arm GNU 14.3.Rel1、Lean 4.19.0、QEMU 10.0.2 及 OpenOCD 0.12.0。与每个构建的版本、运行库、配置、环境覆盖和参数记录交叉检查。后采快照不能补齐当时缺少的独立来源证明。开发用工具和工程包的优化版主机程序分别取摘要。安装包见[解压复验修订](../../tests/acceptance/validation/editor-current.json)及随包清单。本地生成后的 ZIP 另带 SHA-256，未做独立签名或工具资格鉴定。

[桌面包复验](../../tests/acceptance/validation/desktop-retest.json)对比 `382c437` 与 `ddd7eb0`。两包的 14 个二进制及界面资源中 13 项逐字节一致，含 CLI、独立复核器与 VSIX。`SSStudio.exe` 长度均为 68,608 B，差异集中在 PE 编译时间戳的 2 个字节和 .NET 模块标识的 16 个字节。两份宿主分别保留实际摘要，均已用 WebView2 复验。没有把差异抹掉，也未宣称整个 Windows 包逐字节可重现。D01 针对相同有效固件输入跨目录重建，D12 记录实际工具身份。

- [镜像抽查项](../../tests/acceptance/validation/objects-device.json)覆盖全部 55 个 Protected ELF，核对 155 个独立应用实例、向量、ABI、特权指令位置、O0、禁 LTO 与 Lean 调用。9 组共 315 个离线反例均拒绝。[独立制品检查](../../tools/verify/src)另核段、配置、HEX、BIN、入口及链接表。没有建立所有指令与源语义的端到端等价。
- [主机与仿真](../../tests/acceptance/validation/engineering-host.json)覆盖 Rust 全工作区测试和 Clippy、移植检查、配置与故障反例、42 个 STM32 模板构建、37 个仿真与 31 个入门组合。设备修复后另对 12 个使用设备的模板及 F103 空设备模板复验，共 21 份构建或仿真制品。各项摘要、资源与原记录一致。其余模板数据保留原条件。日历、DMA、计费和 RAM 模型分别对照 4,992、4,399、3,627、12,674 行。主机反例及 CPU 代理与硅片实验分别统计。
- [质量表](QUALITY.md)以实际配置为分母。存储 C 的分支方向 178/178、MC/DC 43/43，诊断 C 42/42、13/13。另有 Shell、控制台等未覆盖条件。复用的 Rust 内核条件方向 381/384，三个缺口单独记录。该统计不代表 Rust MC/DC。内核最高复杂度估计 14，ARM 端 12 个和 STM32 端 14 个函数超过 15，安排人工路径审核。unsafe、汇编、工具和依赖仍需独立审核。
- [第三方清单](../DEPENDENCIES.md)与[锁定依赖](../dependencies.json)覆盖包内工具和组件。FatFs、littlefs 使用[独立来源与引入方法](../../community/storage/README.md)，未把上游库或 Cube 包默认为本项目授权。自有代码拟采用 [Apache-2.0](../LICENSE_REVIEW.md)，根授权尚未生效。公开再分发前须明确自有代码许可并逐项复查第三方要求。

### 交给集成方的复用清单

| 证据单元 | 可作为输入 | 必须重新核对的变化 |
| --- | --- | --- |
| 公共内核 | 57 个冻结输入，调度、内存、IPC、预算模型及主机边界用例 | 算法、上限、资源布局、调度或故障政策变更时重跑模型与对应软件检查 |
| CPU 架构 | [类型与 ABI 检查](../PORT_STATIC.md)、汇编入口、浮点上下文和 MPU 样本 | 架构、编译 ABI、指令集、MPU 区数或异常路径变化需重做链接、边界和故障复验。F103C8 只作为 Standard 的交叉编译及 CPU 代理 |
| MCU 和板卡 | 三板时钟表、目标读回、内存银行、计时器、复位与 PLL 样本 | 芯片修订、封装、晶振、分频、缓存、外部存储、板上接线和电源改变时复核实际板。未在本轮接入 HSE 晶体 |
| 官方驱动 | 权限、独占、通道、超时、取消和复用测试 | 必须比较具体 IP、引脚、DMA、IRQ、共享总线、缓存和外设副作用。第三方包在宿主应用内受限，不能继承特权审核 |
| 配置、服务和应用 | [增量分析](../INCREMENTAL.md)、原始工程、接口版本及独立应用摘要 | 头文件、库顺序、权限、端口、服务所有者、预算或间接依赖变化，按影响范围复测，始终复核最终合成镜像 |

申请内部复用时，记录组件版本及许可、预期任务、目标和差异、危害与使用限制、不可继承的证据、补测责任人和复查日期。用 `ss impact` 识别受影响单元，使用 `ss build`、`ss verify` 对真实目标重新生成记录。只允许对已验证的绝对根目录做[受限迁移](../../tests/acceptance/validation/device-host.json)。本次 G474 Standard 内部定时器与 F407 Protected 预算工程分别比对 26 与 31 条命令。新增头文件时均以 SS454 拒绝旧制品，移除测试头后重验一致。此前[10 与 31 条命令的对照](../../tests/acceptance/validation/relocation-current.json)按旧配置保留。链接顺序、工具、头文件、配置、ELF、HEX 或 BIN 不同均须重新评估。缺失必要证据保留 UNKNOWN，匹配失败不得由新路径掩盖。

### 参考与裁剪

- [IEC 61508-3:2010 官方范围](https://webstore.iec.ch/en/publication/5517)用于区分软件生命周期、开发验证工具及相关责任。只参考公开范围，未进行全文逐条符合性评定。
- [ECSS-E-ST-40C Rev.1 第 5.8.3.11 节](https://ecss.nl/wp-content/uploads/2025/05/ECSS-E-ST-40C-Rev.1%2830April2025%29.pdf#page=78)和[验证报告内容](https://ecss.nl/wp-content/uploads/2025/05/ECSS-E-ST-40C-Rev.1%2830April2025%29.pdf#page=188)用于组织从设计成本假设到目标实测的调度复核，以及需求与验证的双向关联。
- [ECSS-Q-ST-80C Rev.2 第 6.2.7 节](https://ecss.nl/wp-content/uploads/2025/05/ECSS-Q-ST-80C-Rev.2%2830April2025%29.pdf#page=54)和[第 6.3.5 节](https://ecss.nl/wp-content/uploads/2025/05/ECSS-Q-ST-80C-Rev.2%2830April2025%29.pdf#page=67)用于组织复用记录、配置相关覆盖、缺陷和复验。本工程中的 PASS 是特定输入上的验收结论，不构成 IEC、ECSS、SIL 或航空航天认证。

后续按优先级先处理 F407 在线读及 H743 长测的独立复位记录。只有声明新的外部事务或扩展设备恢复模式时才补相应实验。固定板卡和最终镜像后才按[长测方法](../LONG_VERIFICATION.md)执行耐久和压力复验。保存启动与复位原因、供电、芯片标识、采样时标和错误。停止进展、异常复位、非预期截止违约、未清理的设备或身份变化都应停止计入连续时长并开问题记录。未开展 24 小时耐久、极限环境、辐射和资格鉴定。
