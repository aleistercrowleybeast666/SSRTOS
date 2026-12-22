# SSRTOS v0.1.0-alpha.1 预览说明

[三步启动](#先运行一个工程) · [开发包](WINDOWS.md) · [性能和资源](PERFORMANCE.md) · [已知问题](KNOWN_ISSUES.md) · [变更记录](../CHANGELOG.md) · [English](QUICKSTART.en.md)

**当前为本地候选版，公开分发暂缓。** 可在指定的 M4/M7 参考配置评估 Standard 和 Protected，试用 SSStudio、CLI 和 VS Code 扩展。受限的物理存储按 Experimental 处理。代码预定采用 Apache-2.0，仍需完成[权属与第三方核查](LICENSE_REVIEW.md)。没有正式标签、认证或产品级可靠性结论。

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

[当前矩阵](acceptance/MATRIX.md)的 A–E 共 128 项，110 PASS、0 FAIL、9 UNKNOWN、9 N/A。另有 4 项研究问题。Standard 共同参考集 23 项，Protected 共同参考集 52 项，均通过。共同集不含全部外设或任意任务期限。汇总中的 0 FAIL 只统计当前判据。B13h 子实验有两份明确的失败记录，均未覆盖或删除。判据按声明选取，缺少必需证据时返回非零。下例最后一条应返回 UNKNOWN。

```powershell
python scripts/check-alpha.py
python tests/acceptance/scope.py --assess Standard
python tests/acceptance/scope.py --assess Protected
python tests/acceptance/scope.py --assess Protected --include A30
```

| 范围 | 本轮结果与证据 |
|---|---|
| 开发工作流 | [预检包](../tests/alpha/results/desktop.json)在独立目录运行原生 WebView2 和隔离 VS Code。核对 122 个 C、120 个 Rust 签名。[43 个 STM32 入口](../tests/alpha/results/templates.json)全部通过目标构建，38 个完成 QEMU 检查，5 个硬件专用工程正确拒绝仿真。[独立安装后的三板烧录](../tests/alpha/results/installed.json)用改过的自检工程，不连接外部输出。 |
| 增量验证 | [142 个当前参考制品](../tests/alpha/results/rebuild.json)有 101 个保持相同，41 个经过针对性的实板复验。[冻结与变更索引](../tests/alpha/results/impact.json)和[双向追踪](acceptance/TRACEABILITY.md)保留原始条件、未提交快照和拒收原因。相同制品不能覆盖新接线。 |
| 软实时存储 | [Protected 多实例](STORAGE.md)将文件请求、数据、日志和故障副本送入有界队列。所有者有各自的应用、线程、预算、MPU 和恢复策略。内核只保留原预分配故障记录。主机、QEMU 和[三板](../tests/alpha/results/storage-boards.json)覆盖双实例、离线、背压、故障、预算和恢复的不同子集。[三路共享记录仿真](../tests/alpha/README.md#同一实例的三路记录和另一实例的重复故障)在 48 个帧内核对 6 次存储应用恢复、队列满、丢旧、半条写入和独立进展。[FatFs 和 littlefs](../tests/alpha/results/storage-files.json)均在 QEMU 的 RAM 介质上挂载、写入、重挂载和回读。 |
| 实板与计时 | [F407VE、G474RC、H743ZI](PERFORMANCE.md)在 144、120、160 MHz 测量，另列 H743 指令缓存对照。单列不同镜像和频率的[八项时序](acceptance/ALPHA_TIMING.md)。[混合负载](../tests/alpha/MONITOR.md)分别在 96、80、128 MHz 短测 120 秒，观察到 807、869、937 次重启。 |
| 边界与复核 | [计数回绕、超支、队列及饱和](acceptance/ALPHA_BOUNDARY.md)的加速主机实验与实板分列。9 项 N/A 逐项检查禁止能力或集成方责任。新增支持或相关输入改变会重新触发适用性检查。 |

F103C8 目前仅有 [Standard 构建和 CPU 代理](F103.md)。其他架构与移植看[静态检查范围](PORT_STATIC.md)。不将三板结果推广到其他芯片、时钟或总线。使用者负责应用正确性、硬件选型、任务成本、干扰、外部安全状态及具体产品验收，见[安全手册](SAFETY_MANUAL.md)。

## 二、存在问题

| 项目 | 已推进的部分 | 仍需解决 |
|---|---|---|
| C03 | 实测切换、IRQ、屏蔽区段、IPC、预算结算、窗口、故障到新代和 CPU 计费。给出采样点、样本数和转换条件 | 异常首尾、全部不可抢占路径、外部中断与 DMA 干扰没有全覆盖。观测峰值不能代替时限保证 |
| C06 | 保存 H743 复位原因、启动计数、现场及连续性。保留先导失败 | 短测未复现历史回退，原因不明。等待带诊断长测，正常结束也不能自动关闭旧异常 |
| C09 | [F407 固件自检和静态对照](../tests/alpha/results/adc-witness.json)显示完整暂停快照有效。OLED 六次写入含关屏。[一字节空闲指令对照](../tests/alpha/results/adc-idle.json)中 NOP / WFI 在线参考字错读分别为 0 / 1,278，各 2,208 字。两者板内均连续校验 598 轮 | 排查涉及休眠的调试采集链路，正式内核保留 WFI。未提交的快照拒收，不能由在线错读认定 ADC 驱动故障或反向排除全部固件问题 |
| C12 | 三板条件分析枚举 40 个相位，示例两个任务的余量为 4 和 0 tick | 第二个任务增加 1 tick 阻塞即失去余量。实际 IRQ、抖动、阻塞和调度成本需由具体配置验证，未证明任意配置的 CPU 最小供应 |
| D08 | [覆盖与静态复核](ALPHA_REVIEW.md)和[工具来源](../tests/alpha/results/origins.json)已更新。生成未签署的审查表 | 部分分支和 MC/DC 未覆盖，133 个估算复杂度超过 15 的函数待分项审查。AI 和自动脚本不具备独立审核身份 |

## 三、等待硬件与台架条件

| 项目 | 当前证据 | 还需要的实验 |
|---|---|---|
| A22c | F407 的 PB10/PB11 OLED 写入和 H743 板载 NOR 读回 | 外部通用 SPI 和 I²C 组合事务，使用独立的设备型号或寄存器对照 |
| A28 | 双端程序和主机校验完成，内部回环单列 | UART 持续收发与双板 CAN 帧往返 |
| A30 | F407 SDIO 单线只读程序和主机拒绝测试 | 真实 SDHC/SDXC 卡读取 LBA 0，与外部已知扇区对照 |
| B13h | 原 P13 禁止策略已变更为有条件支持。[H743 扇区 7 实板](../tests/alpha/results/nor-revoke.json)覆盖读取已进入 FIFO 时所有者异常、旧代失效和重启后新读取。[扇区 7 擦写试验](../tests/alpha/README.md#b13h-写入擦除确认和重启隔离)在限定范围内验证编程、独立读回、完整擦除和异常隔离。180 tick 写入确认与 6 tick 擦除轮询失败，另有两份通过的配置，最后确认空白。另修复[双物理介质示例](../tests/alpha/README.md#双物理介质示例的有限写入)超时重发和日志槽重用问题，已在主机及目标构建上复验 | 原生卡访问、撤销、移除与恢复，编程中断和掉电恢复仍需单独实验。无法确认设备静止时继续隔离。原生 PIO 路径拒绝 DMA |

[连接说明与只读计划](../tests/alpha/LINKS.md)和[12 小时监测](../tests/alpha/MONITOR.md)须在确认接线和测试范围后单独启动。上述 A、C 和 D 项为原 8 项 UNKNOWN。B13h 是本轮新纳入的第 9 项，无原始禁止记录转为通过。

## 四、未来研究

严格物理时间上界、处理器和存储层次完整建模、从 Lean 到最终机器码的端到端证明保留在[研究附录](acceptance/MATRIX.md#research)。现有配置证明、O0、禁 LTO、静态资源、设备权限、MPU、时间隔离和最终制品检查继续约束 Protected。已有模型结论受模型假设限制。任何对外明确承诺的时间或隔离指标仍需相应工程证据。

## 发布前核对

先看[分发限制](LICENSE_REVIEW.md)和[分包说明](WINDOWS.md)。`release.json` 绑定候选版本、完整 Git、SDK 和四个 ZIP。`SHA256SUMS.txt` 仅用于比对字节，须独立核对来源。安装、上板和复核结果记录各自的具体修订。重新打包不会自动产生新的硬件记录。未清理权利和获得明确发布确认前，保持本地候选状态。
