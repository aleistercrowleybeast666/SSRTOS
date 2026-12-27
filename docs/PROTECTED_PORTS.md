# STM32 运行能力与验证记录

先选能运行的模式，再查已有证据。SSStudio 的「芯片资料 → 已安装平台」和 [离线选型页](STM32_MODES.html) 均支持交叉筛选。[全系列统计](STM32_STARTERS.md)列出逐料号构建和占用。[原生支持表](STM32_SUPPORT.md)另列既有批次。CubeMX 的小写 `x` 只占订货号等级位。目录排除 STM32MP 的 Cortex-A 产品和未知型号。

| 运行能力 | `--capability` | 条目数 | 可创建的起步工程 |
|---|---|---:|---|
| 暂不支持 | `unavailable` | 22 | 未达到 Standard 最小模板要求 |
| 仅 Standard | `standard_only` | 716 | 缺少已支持的 Protected 绑定或布局 |
| Standard + Protected | `standard_protected` | 1,704 | 两种模式，具体由 `system.toml` 选择 |

| 验证记录 | `--evidence` | 条目数 | 适用范围 |
|---|---|---:|---|
| 起步配置可用 | `starter` | 2,420 | 可建 Standard 工程。Protected 另看运行能力 |
| 独立起步镜像已核对 | `linked` | 687 | 该目录条目的 Protected 起步镜像已独立链接与复核 |
| 同组四项软件已比对 | `grouped` | 81 | 定时器授权、DMA 恢复、分步访问、ADC 窗口的同组镜像比对 |
| 本型号有历史实板记录 | `board` | 3 | 原配置、原制品、原工况的 Protected 计费记录 |

记录可重叠，不能相加。运行能力和记录均不授权烧录。当前工程的设备、调度和制品需独立检查。命令行读取 `classification.capability`、`classification.evidence` 和 `evidence_reference`。最后一个字段指出证据对应的目录条目，可能带等级占位。目录命令给出 `capability_totals` 与 `evidence_totals`，可同时传入两个筛选条件。

旧四档脚本仍可读取 `classification.key`、`totals`、`stm32_modes.classes` 和 `--class`。原 `protected_capable` 和 `protected_board_verified` 合并为 `standard_protected`，后者另标 `board`。保留[原始目录](stm32-support.json)摘要供历史记录复核。新 SDK 的 `ss catalog` 另提供 `stm32_modes.capabilities` 和 `stm32_modes.evidence`。

例如在已安装匹配 SDK、Rust 目标、ARM 编译器和 Lean 的开发环境中运行以下命令。查询内置型号不需要 CubeMX 数据库。若手工提供数据库、CMSIS 头或固件包，实际输入仍须和已审核的绑定一致。

```powershell
ss stm32 modes --filter G474 --json
ss stm32 modes --capability standard_protected --evidence grouped --json
ss stm32 modes --evidence board --json
ss assess --mcu STM32F446RET6 --json
ss new demo protected_app --mcu STM32F446RET6
ss assess demo --json
ss build demo
ss verify demo
```

在已有目录中也可检查 `ss assess board.ioc --json` 或 `ss assess . --json`。以 `classification.protected_template` 建议的模板为起点。原工程只改模式名不会生成隔离边界。独立工程须使用包含该移植的 SDK 快照。保留自有修改，按 SDK 升级流程更新，重跑验证。当前板 `current_board` 保持 UNKNOWN，直到单独取得该板证据。

## 离线选型和工程创建

下载 [STM32 离线选型页](STM32_MODES.html) 后用浏览器打开。中文和英文均可按型号、内核、运行能力和验证记录筛选。输入 `L476RGT6` 可匹配 `STM32L476RGTx`，额外尾缀仍需与目录相符。命令行可按系列前缀或完整订货号搜索，例如 `ss stm32 modes --filter STM32L476RGT6 --json`。

[便携版全表建项记录](../tests/engineering/portable-modes.json)以 5f3646d 的 Windows 解压包和 DB.6.0.150 内置数据为输入。逐条查询 2,442 个型号，生成并重新检查 2,420 个 Standard、1,704 个 Protected 共享 SDK 工程，其中 318 个使用紧凑模板。这一步只检查建项与配置。每个料号的独立链接、同组代表链接、历史实板记录在页面上分列。详情保留配置和制品摘要，历史结论不能自动匹配当前板。

下表统计选择器返回的首个限制，多项资源同时不足时仅计一次。合计 716 条仅 Standard，另有 22 条 L0 低于当前最小模式的内存要求。

| 首个限制 | 数量 | 现有适配的具体条件 |
|---|---:|---|
| `protected_starter_memory` | 396 | 标称 Flash、连续 RAM 或 MPU 分区不足以放下起步模板。 |
| `f1_compare` | 125 | F1 缺少已审核的独立计时组合。先看 [F103C8](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=18) 和 [F103ZE](https://www.st.com/resource/en/datasheet/stm32f103ze.pdf#page=19) 的计时器表。 |
| `thumb1_port` | 111 | F0 的 M0 没有当前 M0+ 保护入口所要求的组合。 |
| `l1_compare` | 24 | L1 缺少 32 位比较器绑定。参见 [L151C8-A 定时器对照](https://www.st.com/resource/en/datasheet/stm32l151c8-a.pdf#page=28)。 |
| `pmsav8_port` | 24 | N6 仍需 M55 入口与 [RAM 启动适配](https://www.st.com/resource/en/user_manual/um3249-getting-started-with-stm32cuben6-for-stm32n6-series-stmicroelectronics.pdf#page=13)。 |
| `timer_width` | 16 | WB、WL 中的 16 条引用未满足现行独占 32 位比较器要求。 |
| `protected_image_overflow` | 13 | G0、G4 的这些 32 KiB 目标放不下当前 O0 镜像。 |
| `no_tim2` | 7 | [G070](https://www.st.com/resource/en/datasheet/stm32g070cb.pdf#page=24)、[G0B0](https://www.st.com/resource/en/datasheet/stm32g0b0re.pdf#page=23) 的现有计时器不能直接套用 TIM2 方案。 |

上述限制跟随本版移植和内置数据库。将来若支持其他计时器、启动方式或更小布局，需在配置、链接、实测层分别更新相应证据。在 F407VE 和 G474RE 条目中可分开查看起步配置、B3 历史镜像和后续混合负载观测。链接指向完整 SDK 或仓库内的相对路径。另见 [F407 三站记录](../tests/alpha/PORT_NIGHT.md)与 [G474 独立应用台架](../tests/alpha/G474_APPLICATION.md)。后者经已存在的无线应用接收接口更新，仅取得板内校验摘要，不能替代 SWD 全量读回。H743 旧记录仍以原始工况为限。

维护者可在仓库根目录使用本机已编译的 CLI 对照复核。

```powershell
python scripts/stm32_modes.py --check --cli target/release/ss.exe
python tests/engineering/port_evidence.py --cli target/release/ss.exe
node tests/host/stm32-modes.cjs
```

浏览器测试使用本机 Playwright Core 和 Edge，在离线模式运行。替换配置快照前，应先重建相应证据，再用 `--write` 更新 HTML 和全系列表。

**本版实板记录**　STM32F407VET6、STM32G474RET6、STM32H743ZIT6。三块同型号 F407 不重复计数。G474RCT6 用于历史容量配置，未单独计为受测实物。数据库内 2,442 项中，其余 1,701 项可搭载 Protected，716 项仅 Standard，22 项不满足当前起步要求。F4、G4 和 H7 的 579 个 Protected 起步条目已按 [33 个配置分组](STM32_BINARIES.md)独立链接和比对。可从选型页查看[五站观测](../tests/alpha/PORT_NIGHT.md)和[两站设备实测](../tests/alpha/PORT_DEVICES.md)。

[F4、G4、H7 代表验证范围](STM32_REFERENCE.md)单独核对平台共用的软件。选择“起步软件已比对”可筛出已逐份核对的条目。运行能力、验证记录、工程权限与新板的验收状态保持独立。

[带设备授权的四份配置](STM32_REFERENCE.md#带设备授权的配置能复用到哪里)覆盖 81 项原生适配。输入完整料号后，详情给出对应计时器、串口 DMA、ADC 和适用的 SPI。该项覆盖到配置与生成代码。具体接线、外设运行和最终固件需按工程单独核对。

## 两层平台能力

- 原生目标具有独立的控制器目录。由 `protected_scope`、应用权限、预算定时器占用、实际引脚和驱动契约共同决定哪些外设可用。原生 C071、G071 在 Protected 下只开放下一条所列范围。
- `reset_cpu_mpu_compare` 仅提供复位时钟下的单核 CPU、特权切换、静态 MPU、预算比较器及内核服务。沿用 CubeMX 的 `cubemx_standard` 历史标识字段，选模看 `classification`。只允许 IOC 引脚参考和导入基线，禁止设备绑定、时钟重配、外部驱动、重映射、外部 RAM 和缓存。TIM2 或 TIM5 由系统独占。通用 HAL/LL 走 Standard。
- `no_reviewed_binding` 等原因表示当前移植没有可用组合。F1 缺少已审核的 MPU 与 32 位计时组合。STM32F103C8T6 优先用 Standard。软件定时器或可被应用阻塞的轮询不能替代独立比较中断。N6 的 RAM 引导和 M55 入口尚未支持 Protected。
- 所有 Protected 工程保留静态资源、权限、故障恢复、MPU、时间保护、O0、禁 LTO、Lean、影响分析与最终制品核查。检查实际 RAM、异常栈、应用栈、截止期、阻塞与预算。启动时钟和比较器读回不符时停止启动。禁止默默降级。模板可用不保证项目容量或硬件时限。

## 平台检查与依据

1. [目标生成器](../scripts/stm32_compare.py)用本机 CubeMX 索引、ST 官方设备头及固件包核对处理器、FPU、向量上限、定时器地址和位宽、RCC 门控、复位与调试冻结位。[内置表](../tools/config/src/chip/reset/parts.rs)记录目录与设备头摘要。原生变体另由 [variants.py](../tools/stm32/variants.py) 复核。外部源文件不随本项目重新分发。
2. Cortex-M0+ 仅限选定的 PMSAv6 器件。每个线程栈至少 512 字节且为 256 的倍数，低端完整 256 字节禁止非特权访问，扣除保护区后还要给现场和调用链留空间。遵照 [ST PM0223](https://www.st.com/resource/en/programming_manual/dm00104451.pdf) 的 MPU 限制。仅有 HardFault 时不合成状态寄存器、故障地址或 PC。
3. M3/M4/M7 按实装的指令集与浮点 ABI 选择工具链和 MPU 属性。低速复位时钟下，起步模板用较粗的 tick。L1 的 MSI 配置可查 [RM0038](https://www.st.com/resource/en/reference_manual/cd00240193-stm32l100xx-stm32l151xx-stm32l152xx-and-stm32l162xx-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf)。WB 的无线核心需保持未启动，参照 [RM0434](https://www.st.com/resource/en/reference_manual/rm0434-stm32wb-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)。
4. M33 只支持单域启动。按 [Arm PMSAv8](https://arm-software.github.io/CMSIS_6/main/Core/group__mpu8__functions.html) 分割栈两侧的可写区域并检查 RBAR、RLAR 和 MAIR。带安全扩展的适配只读检查当前选项，不能自动切换安全状态。保留配置或厂商启动代码的工程须先检查平台假设。
5. [主机制品检查](../tests/engineering/protected_ports.py)只对实际生成的镜像计数。相同分组只共享列明的属性。QEMU 使用代理 CPU、地址重定位与软件时间。M0+ 在 M3 代理上执行 Thumb-1，不能据此确认 M0+ 总线行为。Lean 结果限现有模型和配置。三种证据均不代替真实外设和物理时间验证。

## 冷启动和多核芯片

当前有 52 个订货引用带第二核条件。只允许主核运行，第二核须自冷启动起一直未被释放。集成方负责确认引导历史、没有进行中的共享总线事务、没有其他写入者。运行前的状态检查不能恢复此前发生的行为。SSRTOS 不修改启动选项，不启动协处理器或无线栈，不提供 SMP。

| `secondary_condition` | 适用引用 | 软件读取的条件 |
|---|---:|---|
| `cm7_only_bcm4_off` | 29 个双核 H7 | 主核为 M7，BCM7=1，BCM4=0，BOOT_C2=0。见 [RM0399](https://www.st.com/resource/en/reference_manual/rm0399-stm32h745755-and-stm32h747757-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) |
| `cm4_only_ese_off` | 5 个 WL5 | 主核为 M4，ESE=0，C2BOOT=0，C2BOOTS=0。见 [RM0453](https://www.st.com/resource/en/reference_manual/rm0453-stm32wl5x-advanced-armbased-32bit-mcus-with-subghz-radio-solution-stmicroelectronics.pdf) |
| `cm4_only_cpu2_held` | 18 个 WB | M4 构建，读 C2BOOT=0，复核 [RM0434](https://www.st.com/resource/en/reference_manual/rm0434-stm32wb-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 与启动顺序 |

硬件条件无法确认时，停止部署并核对[平台实现](../platform/stm32/src/budget.rs)。参见[五组输入和拒绝检查](../tests/engineering/protected-inputs.json)。这些限制不授予外设访问权限。

## 小容量 Protected

[四个小容量镜像的布局检查](../tests/engineering/compact-protected.json)逐份重读 ELF 的栈界限并核对配置证书。C071 和 F373 的 24 KiB 版本保留 20 KiB 内核空间与 4 KiB 应用区。G411 的 22 KiB 连续窗口保留 20 KiB 和 2 KiB。三者内核空间均包括 16 KiB 异常栈和至少 4 KiB 内核数据区。更大的应用如无法满足分区、栈、时限或实际链接检查，构建仍会拒绝。其他目标保持原 24 KiB 内核预留。

| 起步配置 | 已编程 Flash 字节 | 已用或预留 RAM 字节 | 单线程栈字节 | 减去保护和最大现场后的字节 |
|---|---:|---:|---:|---:|
| C071C8 / C071RB | 55,322 | 21,480 | 2,048 | 1,720 |
| G411C8 | 56,622 | 19,432 | 1,536 | 1,296 |
| F373CB | 56,554 | 21,480 | 2,048 | 1,808 |

这些值绑定表中镜像。最右列为对用户代码的条件约束，实测栈水位仍为 UNKNOWN。参见 [ST C071 数据手册](https://www.st.com/resource/en/datasheet/stm32c071kb.pdf) 与 [G4 参考手册](https://www.st.com/resource/en/reference_manual/dm00355726.pdf)。

## 如何区分容量、适配和工程结论

- `ss assess` 的 `protected.adapter` 只说明平台代码存在。看 `classification.protected_possible` 确认起步模板是否适用，接着核对实际工程的 `protected.configuration`。链接后检查 `artifact`。运行效果需另看该实板证据。
- [起步边界复验](../tests/engineering/protected-limits.json)中 716 条仅 Standard 的引用都拒绝两种 Protected 模板。22 条内存不足的引用同时拒绝两种 Protected 模板和 Standard minimal。每个失败都检查没有自动切换模式、没有落下半个工程。
- G071C6、G431C6 具备平台适配，当前 32 KiB 起步配置由 SS015 提前拒绝。把相同封装的 64 KiB 模板按 32 KiB 型号真实容量重建，静态配置成立，但预留 4 KiB 应用区后只余 28 KiB，链接均因内核代码和应用区重叠返回 SS503。G411C6 缺少适配该容量的起步布局，没有借用这两份链接记录。请按标称容量选型，不得扩大可写范围或关闭保护检查。
- [CPU 代理](../tests/engineering/protected-proxies.json)覆盖 G0B1、F207、L496、F746 和 H563 的内存、权限、恢复和调度用例。首轮 19 例成功，H563 的计时用例发生主机超时。[保留失败及同制品复验](../tests/engineering/h563-host-wait.json)显示延长主机等待后正常完成。没有从 QEMU 主机耗时推导目标时间上界。

## 逐个链接的增量复验

[逐型号增量表](../tests/engineering/protected-orders.json)按 `fields` 所列字段保存具体配置摘要、ELF/BIN 摘要、模型检查数、Flash 和 RAM 字节数和反例结果。当前各系列的独立链接数由[起步表](STM32_STARTERS.md)和[代表范围](STM32_REFERENCE.md)同步生成。未运行的其他料号以逐项记录中的 `missing` 为准。离线页对未收录独立结果的条目只显示同组代表，已收录的显示该料号自己的镜像和占用。

G474 的 25 条引用均已逐条交叉构建，原生与通用适配边界见下方。每条配置通过 132 项模型检查，程序占用 56,990 至 57,022 字节，RAM 使用或预留 33,768 字节。25 份硬件配置、ELF 与 BIN 摘要均分别不同。无线实板使用另一份混合负载工程，不能当作这 25 个起步镜像的上板记录。

[首批布局](../tests/engineering/protected-layouts.json)选了 102 个料号分别构建。[差异复查](../tests/engineering/port-recheck.json)对同一批 ELF 和 BIN 再次检查。其余同组成员可按下列方式逐个构建。该过程复用已有的 102 个代表，不把同组的检查结果记成其他型号的独立链接。需要本轮版本所用的 SDK 输入、同版校验器、CubeMX 索引、交叉工具链和 Lean。

```powershell
$env:SSRTOS_CLI = (Resolve-Path target/release/ss.exe).Path
python tests/engineering/protected_orders.py --cache order-lab --plan
python tests/engineering/protected_orders.py --cache order-lab --limit 2
python tests/engineering/protected_orders.py --cache order-lab
python tests/engineering/protected_orders.py --cache order-lab --out target/review.json
```

Windows 可用 `python tests/engineering/order_queue.py --cache order-lab` 代替不限数量的串行命令。并发上限为 2，按可用内存决定何时接收下一项。使用 `--reference-first` 时先处理原生 F407、G474、H743，再处理其余 F4、G4、H7。此参数只影响顺序。只需优先三系列时用 `--reference-only`，进程退出码仅对应请求范围，最终总表仍按全目录复查。同一缓存只启动一个执行器。需要暂停时，在 `target/order-lab` 创建 `pause` 文件，等待当前项完成。移除该文件后用相同参数继续。缓存中的压缩包和失败详情只用于本地复验，不随 SDK 分发。

每项保留两份配置、编译指令、工具信息、Lean 输入与结果、分区、影响报告及最终制品。逐项执行生成、交叉编译、向量检查、适用的比较器和 MPU 表项反例及独立验证。汇总时重开压缩包、复算摘要并复核地址与资源条件。缺份、失败或输入不一致时，禁止给出完整通过结论。某个型号即使通过交叉编译也仍需在实际板卡上核对时钟、MPU、比较器和接入的外设。

## 更换开发板时

当前目录含 25 条 G474 引用，其中 18 条原生适配、7 条通用复位时钟适配。全部能选 Protected 起步模板。板卡型号未知时先查 `ss stm32 modes --filter G474 --json`。LQFP64 的 RC 和 RE 分别用 `g474rc` 和 `g474re`。对 RE 已增加[独立台架准备步骤](../tests/hardware/README.md#更换-g474-时的离线准备)。其他封装先核对对应适配，不能套用 RC 和 RE 的台架。

历史实板依据为 [B3](../tests/acceptance/checkpoints/B3.json) 的三个指定镜像。F407VE、H743ZI 按原配置追溯。G474 实物为 RET6，当时固件按 RCT6 限容，不能把它计入 RCT6 实板或 RE 全容量验证。新 G474 重新确认丝印、容量、供电、接线、允许写入范围与探针绑定，设备标识只保存在本地。先用匹配的无外设起步镜像，再按实测时钟、启动诊断、应用抢占和实际故障恢复记录独立证据。不要沿用旧板绑定或无线升级流程。

[RC 与 RE 离线计划](../tests/engineering/g474-guard.json)以 16 MHz HSI、500 Hz 节拍和 TIM5 CH1 为起点。以下为 RE 专用的 Protected 台架镜像。每份均独立执行配置检查、交叉编译、Lean 配置核对、最终 ELF 校验及五种不一致计划的拒绝测试。计费镜像另有 RC 版本，负例还包括沿用旧板结果。所有行的实板状态为 UNKNOWN。

| 场景 | `g474re` 工程 | Flash 编程字节 | RAM 预留字节 | 配置模型检查数 |
|---|---|---:|---:|---:|
| 访问边界 | memory | 73,366 | 67,552 | 144 |
| 调度与时间窗口 | timing | 70,502 | 67,520 | 144 |
| 预算计费 | quota | 60,934 | 83,496 | 138 |
| 权限 | access | 69,862 | 67,120 | 137 |
| 故障恢复 | recovery | 79,930 | 67,056 | 141 |
| 应用生命周期 | lifecycle | 69,234 | 50,416 | 135 |
| 故障记录 | records | 83,126 | 67,440 | 139 |

有匹配工具链与本地 CubeMX 索引时，可在仓库根目录用 `python tests/engineering/g474_guard.py --keep target/new-g474-plans` 离线重建。输出目录需不存在。要看普通起步工程，请用 `ss new Demo protected_app --mcu STM32G474RET6` 并替换为实际型号。台架会主动制造异常或超预算，普通工程不包含这些负载。
