# 已知边界

## 当前本地预览的使用限制

**先核对起步模板和外设范围**　DB.6.0.150 的 2,442 条 Cortex-M 引用中有 215 条原生适配。其余 2,227 条中，22 条 L0 的 RAM 只有 2 KiB，达不到当前 4 KiB 下限。2,205 条可建立 Standard 最小配置，其中 1,520 条可在[复位时钟约束](PROTECTED_PORTS.md)下建立 Protected 配置。通用 Protected 不授权外设。板级时钟、第二核状态、内存布局、工程实际占用需分别核实。[29 个代表型号](../tests/engineering/cubemx-universal.json)和 [7 个 HAL/LL 工程](../tests/engineering/vendor-cubemx-hal-ll.json)均为 Standard 离线交叉构建与 ELF 核查。新目标实板状态为 `NOT RUN`。

**F407 的内部通信试验**　当前工具链下，历史 `f407ve-stepped` 的两个 8 KiB 应用槽导致 `SS503`。本版[设备镜像](STM32_REFERENCE.md#f4-分步访问配置的容量修正)采用两个 4 KiB 槽，普通用户工程仍按各自的载荷和 MPU 布局分配。旧台架对新布局返回 `SS730`。当前烧录工具接受两份完整、精确匹配的配置，检查最终应用顺序、分区和载荷大小。用 `tests/engineering/reference_device_images.py` 在新缓存生成时，修订版位于 `revised/f407ve-stepped`。历史复现工具仍保留原配置。

**旧源码包**　`preview-8f9849f` 中的源码 SDK 缺 `_release/manifest.json`，解压后虽能编译 CLI，默认新建独立工程会得到 `SS640`。请使用[新工程预览的分包](WINDOWS.md#当前工程包)。旧版 Windows 便携包有单独的项目 SDK 清单。

**旧通用工程**　H5 和 U3 必须复查时钟，H72x/H73x 超过 128 KiB 的 AXI SRAM 需要核对板级选项，见[迁移说明](STM32_CLOCKS.md#通用-standard-的复位时钟与内存)。使用旧生成器的 F328、U5、H7R/S 工程应复查主 RAM 上限和起址。遇到 `SS203` 时，在新目录按原始型号和驱动包生成配置，逐条比较 `hardware.toml`，保留应用改动。旧快照缺少目标摘要会显示 `UNKNOWN`。串口等设备需要显式绑定。SSRTOS 仅为 HAL 提供只读 `HAL_RCC_Get{SysClock,HCLK,PCLK1,PCLK2}Freq` 桥接。依赖 `HAL_RCCEx_Get*Freq` 的 H7 初始化需另行评估，见[厂商驱动说明](STM32_VENDOR.md)。

**历史 Git 提交中的 MAX6675 / TMP102 溯源限制**　17 个历史 `NOASSERTION` 相关文件（`MAX6675`、`TMP102` 及对应测试）已在 `87d0dd5` 从当前源码树彻底移除，且由 [withheld.json](withheld.json) 摘要表与 `kit_layout.eligible()` 在所有 SDK/发布包打包与核验中硬性拦截，当前工作树与分发制品均不含这些文件。但 `87d0dd5` 之前的 Git 历史提交（`e77ccea..bad8383`，含原远端 `origin/main` `e711c76`）仍保留历史对象；在维护者确认是否重写公开历史前，勿直接将含旧历史的仓库设为公开，详见 [LICENSE_REVIEW.md](LICENSE_REVIEW.md)。

**Alpha-1 冻结基线（`bad8383`）与当前主干验收脚本边界**　`tests/alpha/lineage.py`、`scripts/check-alpha.py`、`scripts/alpha_release.py`（硬编码 `bad8383` 预检包与 `SSStudio.exe` 68,608 B 布局）及 `tests/acceptance/scope.py`（锚定 `7505178dc755` 57 文件冻结清单与 `current.json`）均绑定 MIT 转换前的 Alpha-1 冻结修订。当前树中 57 个冻结文件的内核/调度/IPC/上下文/MPU/Lean 核心实现未改动（仅 `core/kernel/comm/Cargo.toml` 增 1 行 MIT 许可元数据、`arch/arm/syscalls.S` 末尾追加 `#ifdef SS_*` 可选外设 SVC 156..193），故上述冻结基线脚本会在当前修订明确报错以防冒用旧实板或旧预检结论；当前版本的验证与制品核查以新提交重跑的主机、配置、交叉编译与新包自检为准，硬件回归记为 `NOT RUN`。

## v0.1.0-alpha.1

**定时器微秒时基取整已修正**　旧版通用 TIM 路由对非整 MHz 输入向下取整分频。使用微秒周期或沿用默认值的输出、计数、捕获及相关触发均应重新检查。F407 TIM3 输入 12.5 MHz、要求 1000 µs，[旧制品](../tests/engineering/timer-clock-before.json)虽通过核查，按寄存器值计算仅 960 µs。当前拒绝无法形成 1 MHz 时基的微秒配置，支持[自动求解与手动计数](STM32_DRIVERS.md)。升级 SDK 后重新计算 CCR、重新生成并构建。[复验](../tests/engineering/timer-clock.json)检查 ELF 和标称周期，未测振荡器和实际输出。

**H7 旧启动引脚范围已修正**　旧 H743 启动适配器只接受 PF3–PF14 和 PG6 等部分引脚。此前符合配置的 FMC SDRAM、USART6 流控等工程可能在初始化阶段返回 Invalid，旧制品检查无法暴露此问题。[失败记录](../tests/engineering/sdmmc-10f-before.json)列出 19 个受影响引脚和 16 个复用组合，包含新增的 SDMMC2_D2。请使用已修复的 SDK 显式迁移并重新构建。新增[封装与启动交叉检查](../tools/config/tests/pin_startup.rs)覆盖 GPIO 及 H7 复用寄存器，另有 [FMC](../tests/engineering/fmc-build-10f.json) 和 [SDMMC](../tests/engineering/sdmmc-pair-10f.json) 制品复验。施加实际信号、验证外接设备和介质仍需目标板。

**G474 台架型号更正（2026-12-22）**　板主复核丝印为 **STM32G474RET6**，停核读回 512 KiB，芯片标识与该板原维护固件的目标一致。早期将实际板型登记为 RCT6 有误。历史表格、旧网页及原始记录中的 `G474RC`、`g474rc` 和 `STM32G474RCT6` 保留当时的构建配置。可追溯至这块板的结果仅证明该配置在该 RET6 样片上的表现。独立 RCT6 实板验证仍为 UNKNOWN。仅靠容量读数不能判定封装或完整料号。

**带启动程序的板卡**　当前 STM32 参考镜像从 `0x08000000` 开始。即使只擦写前几页，也会覆盖该处已有的启动程序。需要保留分区升级时，先核对[启动布局和接收服务](SAFETY_MANUAL.md#已有启动程序的板卡)，不要直接执行通用烧录流程。

| 事项 | 影响范围及当前状态 | 使用限制、原因与复核 |
|---|---|---|
| 四线 SD 卡初版策略匹配错误 | 本地开发中发现，已修复并离线复验。单线旧配置不受影响 | [初次制品检查](../tests/engineering/card-width.json)未发现运行时遗漏宽度位，[F407 反汇编与符号分析](../tests/engineering/card-width-before.json)定位请求被拒绝。新增编译期策略比较、移植变异及协商链接检查，[7 个工程复验](../tests/engineering/card-width-fixed.json)。四线实卡待测 |
| 双物理介质示例 | 旧生成器复用了 RAM 客户，提交后超时会立即重发。NOR 日志会在容量用尽后再次选择首槽 | 新生成器在卡请求出错后停止，并检查 NOR 空槽和容量。已有工程须自行迁移，见[主机复现与目标重建](../tests/alpha/README.md#双物理介质示例的有限写入)。[实际扇区的独立读写恢复](../tests/alpha/FIELD30.md)不覆盖完整的生成器写入策略 |
| B13h，原生存储 | Experimental。[A、H7 的实卡复验](../tests/alpha/LINKS.md#撤销试验实测)支持读命令发出后的取消、超时与换代。A 在刻意暂停轮询后接收溢出，H7 最后一次观测仍有数据在途。H743 已覆盖旧读撤销、换代新读、写入、清理及未确认擦除时的跨代隔离。[双物理所有者短测](../tests/alpha/FIELD30.md)覆盖卡应用暂停时 NOR 独立前进，写入中断未完全验证 | 仅限[公开契约](STORAGE.md)。在途写入结果可能不确定。设备无法安全收回时保持隔离，应用重启不会清除锁存。不能把 RAM 文件系统实验用于实际 TF 卡 |
| B13h，H743 存储时限 | [两份失败配置](../tests/alpha/README.md#b13h-写入擦除确认和重启隔离)保留。180 tick 写入没有成功回复，但标记已落盘。6 tick 工作片未完成擦除校验 | 分别用 600 tick 时限和 9 tick 工作片另行通过。首轮具体撤销点未知。按[时限说明](STORAGE.md#设置写入时限)单独核算，不盲目重试。原 RAM 示例的时限不能直接用于实物写入 |
| SDIO 与 SDMMC1 传输 | 修复并分项复验。原 Protected 在 CMD17 出现接收溢出，放大窗口仍失败。H743 首个裸机对照多读一个字，F407 一个写入配置出现发送欠载 | [首轮数据](../tests/alpha/FOUR_BOARDS.md)与[修复后结果](../tests/alpha/FIELD30.md)分开保留。F407 使用具名传输时钟和写入预填充。H743 分批收取并核对终止条件。仅限单线、单块、PIO，不声称四线、多块命令和卡兼容性 |
| F4-B 卡槽 | 本板例外。原卡在 CMD8 超时，换卡后 CMD55 CRC 错，独立裸机也在 CMD8 失败。两张卡分别在 A 可读 | 不能据此归因于 64 GB 容量或确定具体触点。B 不作卡验证板，保留[换卡和裸机诊断](../tests/alpha/FOUR_BOARDS.md) |
| F4-B 联测的 OLED 超时 | [联测原始记录与诊断](../tests/alpha/LINKS.md#首次失败修复与独立复验)保留 6 tick 的失败配置。16 MHz、O0 下初始化及数据请求未能按时完成 | 现按命令拆分、每次 18 tick，保留线程 24 tick 预算，三端 48 轮通过。其他目标应按调用及步进成本重新核算 |
| CAN 时钟与交付 | F407 的 CAN1 按实际 PCLK1 选 500 kbit/s 分频，仅接受 16 或 24 MHz。旧的单一分频不能覆盖 PLL 配置 | 应用自行确认交付。[拥塞段](../tests/alpha/FIELD30.md)接收端刻意延后，32 个入队仅取到 3 帧。同一次实验中另有 4096 轮经过校验的问答，不能混作无损压力结果 |
| CAN 在线采集 | 初版校验遗漏辅助计数，A 第 21、135 组首快照和 B 第 73 组末快照均读到一对相同的异常字。B 第 101 组首快照有 15 个字相同，含首尾提交 | 保留 [A 原样本](../tests/alpha/results/can-acquisition.json)和[双端复核](../tests/alpha/MONITOR.md)。新检查拒收不满足计数关系的组，CPU 与链路分开评估。[12 小时 CAN 连续性](../tests/alpha/NIGHT.md)仍缺 4 组。短测中 B 的 8,192 次提交有 6 次仲裁失败，成功位图与对端接收位图相符。不能由此推断长测序号缺口的原因 |
| C09，F407 ADC 在线读 | 未解决。[新一轮独立复验](../tests/alpha/MONITOR.md#f4-a-的第二次串口对照与在线访问模式)中，固定 SRAM 对照区合计 1,090/1,840 字错读，向量表 0/920 字错读。首轮运行中 1,300/2,208 个常量错读。[同板对照](../tests/alpha/results/adc-idle.json)仅替换空闲指令。NOP 时 0/2,208，原版 WFI 时 1,278/2,208。均未触发板内校验失败。[独立串口见证](../tests/alpha/FIELD30.md)在第 549 轮收到完整 108 B，板内 884 次比对一致，48 组在线固定参考仍不符 | [固件自检与完整暂停快照](../tests/alpha/results/adc-witness.json)支持目标实际有进展，问题也影响无关静态区。在线异常与空闲休眠相关，探针、总线或调试采集环节未唯一定位。不得用忙等替代正式空闲路径。暂用完整已提交的停核快照，保留 [未提交样本](../tests/alpha/results/adc-open.json) |
| C06，H743 连续性 | 旧版回退原因未知。[新诊断镜像](../tests/alpha/NIGHT.md)在 H7、F4-B 各通过 12 小时。A 进度低于门槛，C 进度偏低且有 10 组采集错误，均为 UNKNOWN | [先导失败与监测](../tests/alpha/MONITOR.md)分开保留。另有[暂停超时](../tests/alpha/results/after-nor.json)，SS721 同镜像复读前进 422 轮。3092511 为工具提示，不能解释长期回退 |
| C06，F4-C 采集 | 最大有效组间隔约 900 s，前后启动次数相同。另有[结束后烧录中断](../tests/alpha/results/relay-interrupted.json)，停核读回两次，两个程序装载段空白 | 采集缺失、调试器烧录和固件执行要分开排查。保留先前的供电与连接异常记录，不据此判定中断原因 |
| A22c、A28、A30 | 真实 CAN、UART 与单线读卡已有[分项证据](../tests/alpha/FIELD30.md)。A22c 的通用组合事务仍缺真实设备对照 | OLED 写入和 QUADSPI 读回不覆盖通用 SPI 或 I²C 的组合事务。固定台架不能推广为通用 USART3、故障总线恢复或所有卡种支持 |
| C03、C12 | [八项测量](acceptance/ALPHA_TIMING.md)已补齐。[供应分析](acceptance/ALPHA_SUPPLY.md)为有条件结论，示例的一个任务没有余量 | 对具体时限重新核对分析输入和干扰，不采用样本峰值作为 WCET |
| D08 | 缺独立审核与充分覆盖 | [覆盖结果、复杂度和范围](ALPHA_REVIEW.md)有工具检查，复核表仍为空。需要独立人员与相应工具条件 |
| 示例迁移 | 本轮已修复。旧生成器引用先前 SDK，会误报不同 SDK 或工具 | [五项复验](../tests/alpha/results/development.json)均匹配。不要混用旧的工程缓存和新工具 |
| 公开分发 | HOLD | 自研许可和第三方权利仍有[待确认项](LICENSE_REVIEW.md)。候选压缩包限本地核查 |

## 既有记录及其他限制

原修订的记录按当时的条件阅读。

- [当前矩阵](acceptance/MATRIX.md)按声明的能力判定。逐项状态、影响、原因、复验和使用限制见[工程报告](acceptance/ENGINEERING.md)。[历史验收](acceptance/README.md)的结论只用于当时的修订。旧保证研究保留原始条件，仅用于追溯。[应用管理](PROTECTED.md)已从已接入的设备、DMA、服务、端口与锁取状态，检查失败时阻止复用。未建模外设、挂死总线、外部副作用和独立故障覆盖仍需逐设备论证。暂停不会自动撤销已发动作。
- F407 本轮[两次不停核 ADC 采集](../tests/acceptance/validation/adc-incidents.json)仍未获得有效结果。停核读取的成功记录只覆盖该观测方式。H743 [长测回退](SOAK.md)保留，三板[约半小时快照](acceptance/TRACEABILITY.md)没有关闭长测问题。
- [外设恢复](acceptance/DEVICE_RECOVERY.md)已覆盖三板独占内部定时器和静默回环，以及 H743 开 D-cache 的 USART2 TX DMA。GPIO 覆盖静态授权和停止时不隐式写寄存器。外部 UART、CAN、独立通用 SPI/I²C 对端及实卡仍无成功记录。D07 的 9 个格式差异已修复。[覆盖和复杂度](acceptance/QUALITY.md)的统计口径只适用于列出的输入。
- [本轮 F407 ADC 记录](../tests/acceptance/validation/device-observations.json)在未提交的第 549 轮拒收两次同一暂停时的读取。另一次不停核读取 23 个字有 20 个相同，表头也损坏。停核下三组完整提交分别推进 16、17、16 轮，在线采集仍为 UNKNOWN。
- [F407 的 D17](acceptance/F407.md) 两次 ADC 运行中读回因错误字段被拒绝，其中一次有重复表头。原因未知。完整复读独立列出。复现时须固定 ELF，区分运行中读取和暂停后读取，若完整记录再现错误则暂停沿用该通过结论。
- 历史[换目录重建](acceptance/FUNCTIONS.md#f44)时原始命令文件包含绝对路径。八个 ELF 一致，原始命令摘要不一致。当前 D01 比较规范化命令、工具、有效输入及最终制品，历史记录保留。旧版[源码复核](acceptance/SOURCE.md)还列出 27 个超出复杂度参考值的移植与 SDK 函数和未完成的独立审查。
- [驱动包](DRIVER_PACKAGES.md)的权限约束不代替源代码审查。普通 `sources` 的来源、Standard 的特权代码和任何绕过平台接口的扩展须由集成方评估。
- G474RCT6 配置仍按 [ST 标称 256 KiB](https://www.st.com/en/microcontrollers-microprocessors/stm32g474rc.html) 定容。历史 SSRTOS 台架仅编程前 128 KiB，未验证完整容量或分区升级。
- 早期台架为三块有线开发板。实测仅适用于已归档的板卡、固件和工作条件，不能推断整机时限、外设电气可靠性或其他板型的行为。
- [应用端口](RECORD_PORTS.md)支持标量、字节流和定长记录。受控共享由内核持有槽并受检复制，未向不同应用直接映射可写指针。广播不对已提交读者回滚，应用须检查各目的端结果。固定块的[零拷贝交接](BLOCKS.md)仅用于应用内的可信线程。内核能检查句柄，无法阻止 C 继续解引用旧指针。
- [预算](TIME_PROTECTION.md)在三个 P0 物理配置上使用 TIM5。计费与比较触发已有实测，PRIMASK、异常排队、外设与存储等待及调度开销仍缺硬件上界。没有无条件的 T+Δ 数值。Protected 可用性按目标和配置检查。
- [精简异常栈](FOOTPRINT.md)只用于符合裁剪条件的工程。栈底标记和水位采样无法穷举异常嵌套，不能单凭示例数值给其他程序配栈。
- [1 kHz 闭环](CONTROL_LOOP.md)的反馈对象是软件模型。SSJ1 的采集区间不含首次分派前的等待，DWT 在睡眠时可能暂停。未接传感器和负载。
- [服务联测](SERVICES.md)使用内存命令、IPv4/UDP 回环和 FAT16 内存盘。固件接收器只校验候选镜像，尚未集成掉电恢复、写入实际分区、启动切换或回滚。
- [实时性检查](REALTIME.md)中的执行时间上界和最低频率仍需外部论证。[指令路径](JOB_PATHS.md)覆盖限定的用户代码，[任务采样](JOB_MEASUREMENTS.md)未跨节拍或再分派。两项都没有给出全系统 WCET。
- [H743 首轮长测有一次计数回退](SOAK.md)。未记录复位来源，原因未知。[独立复测](ENDURANCE.md)与原始时长分开。调试器偶发报告 M7 错误暂停并超时。跨发布的 RAM 读取被拒绝，重试条件见[台架](../tests/hardware/README.md)。
- 早期实验中，F407 和 H743 的 UART 发送端已提交数据，主机未收到预期帧。G474 未动 ESP32-S3 固件。CAN 和 FDCAN 使用内部回环。当时没有外部对端或卡的实板结论。新四板台架的 F407 外部链路与单线实卡见上表，F103 仍无实板结论。定时器引脚波形和模拟精度归板级集成。
- Cortex-M 的部分型号借用指令兼容的模拟平台。[架构检查](ARCHITECTURE_TIMING.md)和中断实验覆盖了 Cortex-R 和 RISC-V 的所列配置，不能外推到完整板级支持或多核一致性。
