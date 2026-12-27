# SSRTOS v0.1.0-alpha.1 预览说明

[三步启动](#先运行一个工程) · [开发包](WINDOWS.md) · [性能和资源](PERFORMANCE.md) · [已知问题](KNOWN_ISSUES.md) · [变更记录](../CHANGELOG.md) · [English](QUICKSTART.en.md)

**当前为本地候选版，公开分发暂缓。** 可在指定的 M4/M7 参考配置评估 Standard 和 Protected，试用 SSStudio、CLI 和 VS Code 扩展。受限的物理存储按 Experimental 处理。自研部分采用 [MIT](../LICENSE)，[第三方声明及排除范围](LICENSE_REVIEW.md)单独管理。没有正式标签、认证或产品级可靠性结论。

> **当前分支**保留 `bad8383` 的历史参考板和预检记录。新一轮 [STM32 离线复核](HANDOFF.md)把目录身份、最小配置、交叉构建和实板证据分开。2,442 条 Cortex-M 引用中已含 215 个原生料号。其余 2,227 条中 2,205 条通过通用配置检查，22 条内存不足。按 CubeMX 的 Family 字段覆盖 25 个系列，完成 29 个代表目标、1 个额外混合 IOC 工程、7 个本地 HAL/LL 工程的 ARM 构建和 ELF 核查。该批通用建项和驱动构建未接板。详见[支持表](STM32_SUPPORT.md)和[使用限制](KNOWN_ISSUES.md)。
>
> 本分支的[三档能力与验证记录](PROTECTED_PORTS.md)中，可搭载 Protected 的起步配置共 1,704 条，含 3 条有历史实板记录的型号。184 条来自原生目录，1,520 条来自通用复位时钟适配。可用范围由实际工程决定。本轮的[有线实验](../tests/alpha/PORT_NIGHT.md)和[G474RE 应用实验](../tests/alpha/G474_APPLICATION.md)仍属于原先的三种型号。

面向这版的选型见 [F4、G4、H7 代表验证范围](STM32_REFERENCE.md)。起步镜像的软件比对只覆盖列出的代码与配置。实际板、应用、引脚、DMA 或外设不继承代表板的通过结论。

## 本次移植分支的补充结果

| 范围 | 起步配置独立构建和组内比对 | 同组原生条目 | 该型号有实物 |
|---|---:|---:|---|
| F4 | 211/211 | 18 | STM32F407VET6 |
| G4 | 168/168，另 14 条仅 Standard | 48 | STM32G474RET6 |
| H7 | 200/200 | 15 | STM32H743ZIT6 |

- [33 组起步软件](STM32_BINARIES.md)覆盖 579 个不同条目。F407、G474、H743 三个子系列合计 49 个，其中 32 个复用同组原生移植，17 个通用条目仅比对了共同内核配置和各自的复位启动条件。实板记录仍限对应型号。
- 81 个原生条目的 324 份设备镜像各自构建、核查并与相应组的基准比对。在 [F407 和 H743](../tests/alpha/PORT_DEVICES.md)上另验 4 个片内外设应用。G474RE 保留双引导程序，四个设备镜像没有通过无线通道上板。
- 重开后的 12 小时观测中，四站有线各 144 组、无线 145 对。F4-A 与 F4-C 原判 UNKNOWN，四个有线站的工程复核均 PASS，无线应用观测 PASS。首段中断不计入。
- 本地开发套件并未整体烧录到每个参考目标。包内 `hardware=NOT_RUN` 与各个实测固件的摘要分别记录。正式发布前应选择许可范围清楚的源快照，核定当前预发布的制品与实验清单并重新绑定正式网站。历史版本的冻结校验仍保留。

## 先运行一个工程

首次上板前请检查[启动程序和应用区布局](SAFETY_MANUAL.md#已有启动程序的板卡)。通用烧录会从内部 Flash 起点覆盖已有程序。下文的 G474RC 是历史构建标识，实物复核为 RET6，适用范围见[型号更正](KNOWN_ISSUES.md)。

1. Windows x64 解压 `windows-x64` 包，进入含 `manifest.json` 的目录。按[安装和核对](WINDOWS.md)配置工具，执行 `python scripts/release.py --check-installed`。
2. 打开 `dist/SSStudio.exe`，选择 `components` 和自己的目标型号。或在 PowerShell 7 执行以下命令。使用尚未创建的工程目录。无板时可直接完成仿真。
3. 打开 `hardware.toml` 看芯片与资源，在 `system.toml` 调整应用和权限。修改后重新验证并构建。需要隔离存储时，在另一新工程选择 [dual_storage](../examples/dual_storage/README.md)，先运行 RAM 版本。

```powershell
. .\scripts\env.ps1
ss doctor
$p = Join-Path $HOME 'SSRTOS-Sampler'
ss new $p components --mcu STM32F407VET6
ss validate $p
ss build $p
ss verify $p
ss test $p
ss verify $p --simulation
```

开发包不内置编译器、证明器、QEMU 或调试器。仿真镜像不得烧录。需要用实板时先看[目标确认和烧录计划](../README.md#第一次上板)。更换 SDK 时使用同一版本的 CLI、配置生成器、头文件和扩展，在新目录重新生成结果，切勿沿用旧 `.ss` 制品。

## 一、已经完成的参考范围

[验收矩阵](acceptance/MATRIX.md)的 A–E 共 128 项，另有 4 项研究扩展。当前合计 **112 PASS、0 FAIL、7 UNKNOWN、9 N/A**。[九项复核与判据](../tests/alpha/CLOSEOUT.md)保留原始合并项、失败和实物边界。 Standard 和 Protected 的共同参考集分别有 23 项和 52 项。共同集不覆盖全部外设或任意任务时限。单项实验中的失败单独保留。按声明选取判据，必要证据缺失时返回非零。下例最后一项涉及原生存储。

```powershell
python scripts/check-alpha.py
python tests/acceptance/scope.py --assess Standard
python tests/acceptance/scope.py --assess Protected
python tests/acceptance/scope.py --assess Protected --include A30
```

| 范围 | 本轮结果与证据 |
|---|---|
| 开发工作流 | [安装预检](../tests/alpha/results/desktop33.json)在独立目录运行 WebView2 和隔离 VS Code，核对 15 项原生操作、23 条扩展命令和[33 项前端检查](../tests/alpha/results/frontend34.json)。[43 个 STM32 模板](../tests/alpha/results/templates33.json)完成目标构建，38 个完成 QEMU 检查，5 个硬件专用工程按预期拒绝仿真。[本轮预检包](../tests/alpha/results/installed34.json)在 A、H7 真实烧录并读回，运行 461、458 轮。[旧预检包三板烧录](../tests/alpha/results/installed.json)按原版本保留。 |
| 增量验证 | [142 个参考镜像](../tests/alpha/results/rebuild31.json)在 SD 传输与 CAN 分频修正后独立复建。127 项制品相同，其余 15 项[实板复验通过](../tests/alpha/REBUILD31.md)。[双向追踪](acceptance/TRACEABILITY.md)保留配置与证据边界。镜像不变不能代替新接线复核。 |
| 软实时存储 | [Protected 多实例](STORAGE.md)将文件请求、数据、日志和故障副本送入有界队列。所有者有各自的应用、线程、预算、MPU 和恢复策略。内核只保留原预分配故障记录。主机、QEMU 和[三板](../tests/alpha/results/storage-boards.json)覆盖双实例、离线、背压、故障、预算和恢复的不同子集。[三路共享记录仿真](../tests/alpha/README.md#同一实例的三路记录和另一实例的重复故障)在 48 个帧内核对 6 次存储应用恢复、队列满、丢旧、半条写入和独立进展。[FatFs 和 littlefs](../tests/alpha/results/storage-files.json)均在 QEMU 的 RAM 介质上挂载、写入、重挂载和回读。 |
| 实板与计时 | [F407、G474、H743](PERFORMANCE.md)在 144、120、160 MHz 测量，另列 H743 指令缓存对照。单列不同镜像和频率的[八项时序](acceptance/ALPHA_TIMING.md)。[混合负载](../tests/alpha/MONITOR.md)早期分别在 96、80、128 MHz 短测 120 秒，观察到 807、869、937 次重启。 |
| 四板实物对端 | A28 的 [CAN 与 UART](../tests/alpha/FIELD30.md)分别完成 4096 轮外部 CAN 问答和两个方向各 8192 B 的串口校验。串口分次换向。CAN 拥塞段与成功往返分开统计。[三板联合链路](../tests/alpha/LINKS.md#首次失败修复与独立复验)完成 48 轮。独立验证 CAN 双端发送成功与接收位图一致，B 仲裁失败的 6 次提交没有交付。A30 的 H743 和 F4-A 单线卡各读 8 次、各 4,096 B，摘要匹配独立裸机。B 的卡槽另列板级例外。 |
| 边界与复核 | [计数回绕、超支、队列及饱和](acceptance/ALPHA_BOUNDARY.md)的加速主机实验与实板分列。9 项 N/A 逐项检查禁止能力或集成方责任。新增支持或相关输入改变会重新触发适用性检查。 |

F103C8 目前仅有 [Standard 构建和 CPU 代理](F103.md)。其他架构与移植看[静态检查范围](PORT_STATIC.md)。不将三板结果推广到其他芯片、时钟或总线。使用者负责应用正确性、硬件选型、任务成本、干扰、外部安全状态及具体产品验收，见[安全手册](SAFETY_MANUAL.md)。

## 二、存在问题

| 项目 | 已推进的部分 | 仍需解决 |
|---|---|---|
| C03 | 实测切换、IRQ、屏蔽区段、IPC、预算结算、窗口、故障到新代和 CPU 计费。给出采样点、样本数和转换条件 | 异常首尾、全部不可抢占路径、外部中断与 DMA 干扰没有全覆盖。观测峰值不能代替时限保证 |
| C06 | 保存 H743 复位原因、启动计数、现场及连续性。[先导与中断记录](../tests/alpha/results/soak-history.json)与[四站 12 小时结果](../tests/alpha/NIGHT.md)分开。H7、B 通过，A 进度不足，C 进度不足并缺 10 组 | 历史回退原因不明。各板按原始起止、连续采样与进度判定，不拼接记录 |
| C09 | [F407 板内、串口与调试口对照](../tests/alpha/FIELD30.md)在第 549 轮收齐 108 B。板内 884 次比对一致。先前[空闲指令对照](../tests/alpha/results/adc-idle.json)中 NOP / WFI 参考字错读分别为 0 / 1278，各 2208 字 | 两次串口对照各 48 组在线参考均有错。[第二轮](../tests/alpha/MONITOR.md#f4-a-的第二次串口对照与在线访问模式)的 Flash 对照字都正确，SRAM 对照错读 1,090/1,840。保留 WFI，拒收未提交帧。无法单靠错读判定 ADC 驱动故障或排除其他缺陷 |
| C12 | [十组条件分析](acceptance/ALPHA_SUPPLY.md)按相位复核。混合负载余量 1 tick，H743 双物理介质的控制、卡、NOR 分别为 2、24、10 tick | 混合负载每帧另加 1 tick 中断成本，最小余量变为 −1。集成方须核对频率、IRQ、阻塞、执行成本及调度开销。4 ms 承诺的前提仍不足 |
| D08 | [覆盖与静态复核](ALPHA_REVIEW.md)和[工具来源](../tests/alpha/results/origins32.json)已更新。生成未签署的审查表 | 部分分支和 MC/DC 未覆盖，133 个估算复杂度超过 15 的函数待分项审查。AI 和自动脚本不具备独立审核身份 |

## 三、需补充的实物证据

| 项目 | 当前证据 | 还需要的实验 |
|---|---|---|
| A22c | F407 的 PB10/PB11 OLED 写入和 H743 板载 NOR 读回 | 外部通用 SPI 和 I²C 组合事务，使用独立的设备型号或寄存器对照 |
| B13h | [H743 双物理所有者](../tests/alpha/FIELD30.md)36 轮内完成 16 个 TF 片段与 26 次 NOR 读，卡应用停止期间 NOR 继续 4 次。A、H7 在受控 TF 扇区写后逐字节恢复。历史 [NOR 故障隔离](../tests/alpha/README.md#b13h-写入擦除确认和重启隔离)保留两份失败配置 | [A、H7 的只读撤销](../tests/alpha/LINKS.md#撤销试验实测)已覆盖 CMD17 发出后取消、超时及应用换代。原生介质为 Experimental。仍需介质移除、在途写入中断及安全恢复证据。写入结果不明时不得盲目重试。不能确认设备静止时继续隔离 |

[实板试验](../tests/alpha/LINKS.md)与[长测采集](../tests/alpha/MONITOR.md)有各自的权限、接线与判据。上轮九个待验编号均沿用。A28 和 Standard 的 A30 已按实物对端通过。A22c、B13h 单独评估，Protected 选择 A30 时自动保留 B13h 依赖。B 卡槽及缺少额外板卡不构成内核缺陷。请勿通过更改板名直接运行实板操作。

## 四、未来研究

严格物理时间上界、处理器和存储层次完整建模、从 Lean 到最终机器码的端到端证明保留在[研究附录](acceptance/MATRIX.md#research)。现有配置证明、O0、禁 LTO、静态资源、设备权限、MPU、时间隔离和最终制品检查继续约束 Protected。已有模型结论受模型假设限制。任何对外明确承诺的时间或隔离指标仍需相应工程证据。

## 发布前核对

先看[分发限制](LICENSE_REVIEW.md)和[分包说明](WINDOWS.md)。`release.json` 绑定候选版本、完整 Git、SDK 和四个 ZIP。`SHA256SUMS.txt` 仅用于比对字节，须独立核对来源。安装、上板和复核结果记录各自的具体修订。重新打包不会自动产生新的硬件记录。未获得明确发布确认前，保持本地候选状态。
