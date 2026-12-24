# 移植指南

先区分工作范围，再选择一块没有接入危险负载的板。先用内部时钟、调试口、一个线程和零活动引脚验证最小系统。每次只增加一类硬件，保留能回到上一状态的配置与镜像。本文使用 Cortex-M 作为参考实现，移植契约本身不要求特定指令集。

|变更|向导级别|优先检查|需要重新确认|
|---|---|---|---|
|同料号换板|pcb|工程的 hardware.toml、原理图、供电和复位|封装、复用、外设实际连线、上电输出和调试保留脚|
|同系列换料号|part|tools/config/src/chip.rs、platform/database|可用容量、IRQ 表、DMA 路由和勘误|
|新 MCU 系列|family|platform、tools/config、tools/cli、tools/verify|复位时钟、存储域、中断、设备 IP、启动链接与镜像独立复核|
|新 CPU|arch|arch、汇编入口、ABI 和工具链|现场、特权、异常、访存顺序和计时原语|

通用调度与计费状态在 kernel 中，CPU 异常入口放在 arch。片内控制器放在 platform，板上连线归工程配置，板外设备由对应应用或驱动维护。新板无需为了 GPIO 复用更改调度器。平台维护者记录芯片修订和已知问题，说明哪些型号或功能要禁用。设备协议、业务逻辑、任务时限和整机环境验证由集成方负责。

## 从已有平台开始

在仓库根目录使用已配置的 [Windows 工具环境](WINDOWS.md)。以下 PowerShell 命令不连接硬件。每次运行会生成一个新目录。

```powershell
. .\scripts\env.ps1
cargo build --locked --offline -p ss-cli -p ss-verify
$ss = (Resolve-Path .\target\debug\ss.exe).Path
$dir = Join-Path $env:TEMP ("ss-board-" + [guid]::NewGuid())
& $ss port new $dir --mcu STM32F407VET6 --level pcb
$plan = & $ss port inspect $dir --json | ConvertFrom-Json
$plan.data.capabilities.checks
$plan.data.port_impact
& $ss port check $dir
& $ss build $dir
& $ss verify $dir
& $ss port test $dir
& $ss port report $dir
```

- new 创建无活动外设的参考工程和 .ss/port 下的核对单。已有工程从 inspect 开始。修改前先查看 hardware.toml 的料号、封装、复位时钟及可分配区域。system.toml 选择 Standard 或 Protected。
- inspect 读取当前稿。check 要求工程通过配置检查和当前适配能力检查。可在两条命令末尾加上 `--svd D:\DevicePack\chip.svd`。使用 SVD 后，后续检查与生成传入同一文件，便于比较。
- generate 显式更新 .ss/port 下的参考快照、模板和复查清单。先保存待复核差异，再运行 `& $ss port generate $dir`。此操作会替换旧的生成目录。手写代码应放到生成目录外。
- build 与 verify 针对目标制品。test 在有代理的目标上调用本机 QEMU。默认观察首次分派、应用入口和三次 SysTick，自测工程按自己的终止条件判定。report 分列固件和模拟器记录。缺少其中一项时保留该项的原因。

## 从未知处理器开始

先用占位料号生成草案。若尚不清楚 MCU，使用独立名称，避免意外继承某款已支持芯片的寄存器地址。

```powershell
$draft = Join-Path $env:TEMP ("ss-port-" + [guid]::NewGuid())
$created = & $ss port new $draft --mcu Future32 --level arch --json | ConvertFrom-Json
$created.data.inspection.missing
$folder = $created.data.output
rustc --edition=2021 -Dwarnings --test "$folder\minimal.rs" -o "$draft\template.exe"
& "$draft\template.exe"
rustc --edition=2021 -Dwarnings --crate-type=lib --target thumbv7em-none-eabihf "$folder\minimal.rs" -o "$draft\template.rlib"
```

最后一条要求预装对应的 Rust target，只检查无标准库的编译。生成的 required.rs 给出 CPU、芯片、时序和板级接口。minimal.rs 给出分频检查、实际时钟读回、比较计时器准备和回绕截止时刻示例。示例中的 Fake 只在主机测试中编译。未配置的 TickPlan 拒绝启动。两个文件都不会自动链接到固件。模板禁止 unsafe，实际寄存器访问及上下文汇编由单独的底层适配包提供。

对于上面的草案，预期 Flash、RAM 和时钟为零，capabilities.supports 的两个值为空，静态状态 FAIL。`ss port check` 和 `ss build` 返回 SS202。登记前不能从草案烧录。按以下顺序接入真实实现。

1. 持有器件资料、勘误表和板级原理图后，给出精确料号、指令集、浮点 ABI、可用的物理内存区及寄存器复位值。登记 tools/config/src/chip.rs，映射到 tools/cli/src/port/capabilities.rs 中经审查的适配器。未知能力保持空值，缺失项保持禁用。改写 hardware.toml 的 external 注解、SVD 或快照不会授予能力。
2. 在独立平台目录实现复位、时钟、中断应答和存储器配置。先只实现 Standard 所需的路径。掩蔽普通中断后读回时钟，验证分频，初始化向量与栈，确认首帧可恢复，再允许分派。可选的远端核、DMA 或保护接口缺失时返回 Unsupported 或不可达。启动路径任一步失败都保持安全状态。
3. 同一 CPU 优先复用 arch 中的入口与切换。新 CPU 按下表逐项实现。核对 tools/cli/src/build.rs、编译目标、链接文件、ABI、向量表及 tools/verify 中独立读取 ELF 的规则。失配时补负例。SSRTOS 的例程不会为未知平台推断异常格式。
4. 加入片内外设实例时更新 platform/database、tools/config/src/hardware.rs 和对应驱动。先配置 init = 0 核对路由，再逐个启用。每次检查实际占用、失败返回、无阻塞期限和异常退出时的资源回收。
5. 需要 Protected 时，先实现硬件特权、隔离、可恢复异常和独占比较源。保持原有静态资源、权限、时间窗口、编译、Lean、增量与最终镜像检查。按[时间保护](TIME_PROTECTION.md) 重新验证该平台的计时假设和中断延迟。缺少必需项时拒绝该配置。能力有限的平台可显式选用支持的 Standard 子集。

|能力|适配约束|应当运行的正例和反例|
|---|---|---|
|上下文切换|定义栈对齐、初帧、入口参数、退出陷阱、保存集和异常返回方式|首帧、切换、嵌套抢占、浮点现场、栈边界、非法帧|
|中断及临界区|保存并恢复进入时的屏蔽值，规定嵌套次序，列出无法屏蔽的来源|嵌套退出不提前开中断，临界区内并发唤醒，测量最长屏蔽区间|
|原子性及顺序|说明谁能修改每项共享状态，区分普通内存、外设寄存器及指令同步|抢占下更新、发布后读取、屏障与重排审查。局部关中断仅能约束本核|
|高精度计时|记录单位、位宽、采样界限、睡眠与变频约束。比较值写入时若截止已过须立即挂起|零授权、回绕、切换碎片、双重扣费、超限停机、唤醒和频率异常|
|内存和特权|每次切换前装载分区，完成必要同步，再以受限权限返回|合法首尾字节、越界、跨区、只读写入、禁止执行、非法系统调用指针|
|缓存和 DMA|声明总线可达性、缓冲区独占、行对齐及清理顺序|不可达地址、邻接缓冲区、超时、取消、故障时仍在途的事务|
|异常和恢复|先校验不可信栈范围再读现场，先隔离再撤销设备访问。无法证明停止时保留隔离|应用故障后健康任务持续前进，失效现场、重复重启、内核故障安全停机|

## 区分移植和外设能力

CPU 端口核对任务启动、切换、异常与所需隔离机制。板级配置列出可使用的时钟、内存和设备。按设备分别注明未适配、受限支持和已验证的组合。某个外设存在勘误或精度限制时，可先提供不依赖它的配置。对不满足前提的请求明确拒绝或提供有文档的替代实现，不能静默降级既有保证。

驱动按[接口和恢复契约](acceptance/DEVICE_RECOVERY.md)检查短时功能、错误状态、超时、权限和应用换代。芯片支持、GPIO 授权、通信对端可用与模拟信号精度应分开记录。例如 F103 的 I²C 适配应列出采用的 IP、适用修订、已处理和未覆盖的错误条件。其他架构的 ADC 即使已能转换，也只能报告适用的码值和约束。外部电平、时序波形、测量精度及校准由产品方验收。

## 读取自检和增量结果

向导和自动化读取 `--json` 输出的 ok 与 data，错误时保留 code 和诊断。new、generate 的检查结果在 data.inspection 下，其他操作在 data 下。配置无效时可先用 inspect 读取 diagnostic，修复后重新运行 check。不要只依据进程退出码判断实板能力。

|字段|判读方法|
|---|---|
|capabilities.scope|board_plan 是目标配置，cpu_reference 是 CPU 模型，experimental 为既有非 Cortex-M 实验配置，draft 为未知目标|
|capabilities.supports|静态平台支持范围。true 只表示适配器已登记，false 表示不支持，null 表示未知|
|capabilities.checks|每项列 supported、required、active、status 和 source。active 指校验过的目标配置计划启用该路径，寄存器状态需另行读回|
|capabilities.status|PASS 表示本配置需要的静态适配项通过，FAIL 表示已知不匹配，UNKNOWN 表示所需资料不足，N/A 表示本范围不适用|
|capabilities.active_devices|只列出配置校验后 init = 1 的设备。停用的声明仍可能占用引脚和 IRQ|
|capabilities.budget_timer|使用与配置器相同的计时器表。可选硬件存在时仍需看 active。物理 F407、G474、H743 的 Protected 计划独占 TIM5 CH1 和 IRQ 50，Standard 不占用|
|hardware_status 与 execution|缺少匹配的实板记录时保留 UNKNOWN。port test 成功只产生 simulation 范围的结果，实物计时器与实板在该次运行中均为 N/A|
|port_impact|对照上次生成的 capabilities.json，列出变化的输入域和建议复查项目。首次检查、快照损坏、目标变化或适配契约变化都提示全面复查|

SVD 只解析本地 UTF-8 设备名称、外设基地址和中断清单。核对已选实例和配置的 IRQ，Protected 还核对独占计时器。派生寄存器、别名、数组、寄存器语义及实际连线需人工确认。SS631 表示资料被拒绝，SS632 表示实例或 IRQ 有差异。SS633 表示静态适配缺项，SS634 提醒检查期间配置发生变化。

port_impact 只比较目标、板级、时钟、内存、设备、system.toml 及向导契约。摘要用于发现误改。每次重新从配置和 SDK 表推导当前能力。源码、工具链、应用二进制和实际台架的变化还需独立检查。运行 `ss impact`、`ss build` 和 `ss verify` 复核制品依赖及差异。相同 CPU 的不同 MCU 应分别保存基线。

### 开发者与自动化回归

```powershell
python tests/host/port_contract.py --cross --qemu
python tests/acceptance/meter_model.py
```

第一条在临时目录核对四个 MCU、未知草案、模板、SVD、实际启用的外设和增量范围。可省略 --cross 跳过 M3、M4/M7 的模板交叉编译，省略 --qemu 跳过 Standard 和 Protected 的代理试验。第二条检查计费数学模型并与 Rust 重放相同输入。两条都不操作开发板。

真实板上先记录完整料号、板号、供电、调试探针、固件与配置摘要，确认功率输出隔离后按[台架流程](../tests/hardware/README.md)执行。记录每项判据、观测值、未接线设备和未覆盖路径。内部回环与外部链路单列，实测最大耗时和经论证的上界单列。

## IOC 导入

```powershell
ss import-ioc tests/host/fixtures/reference.ioc --json
$project = 'D:\Work\control_board'
$proposal = ss import-ioc tests/host/fixtures/reference.ioc $project --json | ConvertFrom-Json
$proposal.data.changes | Format-Table field,current,incoming,resolution
$proposal.data.clock_review
# 确认差异且 can_apply 为真后，再单独执行带本次摘要的写入命令
# ss import-ioc tests/host/fixtures/reference.ioc $project --apply --review $proposal.data.review --json
```

输入为 UTF-8 CubeMX 属性表。无歧义时识别 CPN、UserName、封装。型号范围无法唯一确定时需提供 --mcu。测试资料是自行构造的用例，不代表实际板卡。工具列出引脚、外设、复用、时钟意图、DMA、IRQ、冲突、未识别字段和建议的 hardware.toml。按 [CubeMX 用户手册 UM1718 的时基章节](https://www.st.com/resource/en/user_manual/dm00104712-stm32cubemx-for-stm32-configuration-and-initialization-c-code-generation-stmicroelectronics.pdf#page=123) 检查 HAL 与系统时基的占用。属性格式另参考[公开 F407 工程的 IOC](https://github.com/prtzl/stm32/blob/master/STM32-project-template.ioc)。

* 默认预览。`--out` 仅写到新文件。按[三方合并流程](CONFIGURATION.md#逻辑设备和-cubemx-再导入)核对差异、冲突和摘要。`--apply` 先校验并备份，保留板名、应用、逻辑设备绑定和内存限额。
* 默认 init = 0。--enable USART2,GPIOD 只将列出的设备标为由 SSRTOS 初始化。未启用时 DMA 请求只记入 external 的注解。启用时再检查固定映射。时钟树按整体复核。缺少源选择时保留当前计划，不支持的显式配置须先处理。
* 导入器不执行 CubeMX 或初始化脚本。Standard 可[显式选择 HAL 或 LL](CONFIGURATION.md#选择-stm32cube-hal-或-ll)。引入自行审阅的厂商初始化代码时，必须先划分所有权。内核独占异常向量、SysTick、SVC 与 PendSV。同一硬件不得在两个初始化流程中重复启用。已识别 IRQ 编号只代表配置分配，实际 ISR 覆盖见驱动说明。

## STM32F103C8T6 · LQFP48

[ST 数据手册 DS5319](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf) 和 [ST CMSIS 设备定义](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xb.h) 对应中容量 Cortex-M3。配置限定 Flash 64 KiB、SRAM 20 KiB、复位 HSI 8 MHz、43 个外部向量槽、软浮点 ABI。C 使用 -mcpu=cortex-m3 -mfloat-abi=soft，Rust 使用 thumbv7m-none-eabi。此型号缺少 MPU，拒绝开启 MPU 和 Protected。

```powershell
ss port new D:\Work\m3_control --mcu STM32F103C8T6 --level family
ss build examples/f103
ss port test examples/f103
ss test tests/simulation/f103
ss build tests/hardware/f103
ss flash tests/hardware/f103
```

F103 的 SPI1、I²C、双串口和 ADC1 见 [F103 外设表及测试边界](F103.md)。

默认 examples/f103 不更改引脚。最后一条仅预演。台架工程使用 PA2/PA3 上的 USART2 和内部 TIM2。可选 TIM2_CH1 为 PA0。GPIO 使用默认复用和 CRL/CRH，保留调试、时钟及 BOOT1，PC13 使用前应核对数据手册对输出驱动和负载的限制。串口按 16 倍采样，校验分频器与不超过 2% 的理论分频误差，实际链路另计 HSI 误差。TIM2 采用 1 µs 时间基和 1 到 65535 µs 周期。Flash 接口只允许对齐读取。

[QEMU 的 STM32 机型](https://www.qemu.org/docs/master/system/arm/stm32.html) 中 netduino2 使用 F205。选用它覆盖 M3 CPU、Thumb 指令、异常和定时器，链接范围保留目标 F103 的 64/20 KiB 限制。本机 QEMU 10.0.2 的 stm32vldiscovery 模型只有 8 KiB SRAM，放不下以 20 KiB 顶部作为初始 MSP 的原始布局。不能通过此次运行认定 F103 时钟、引脚、总线、DMA 或实时时间已验证。

## STM32G474RET6 与 STM32G474RCT6 · LQFP64

[ST 数据手册 DS12288](https://www.st.com/resource/en/datasheet/stm32g474re.pdf) 和 [G474 CMSIS 定义](https://github.com/STMicroelectronics/cmsis-device-g4/blob/master/Include/stm32g474xx.h) 对应 Cortex-M4F，102 个外部向量槽，HSI16，RE 和 RC 的 Flash 上限分别为 512 和 256 KiB。三板隔离台架只使用前 128 KiB。RAM 只分配 SRAM1 和 SRAM2 的连续 96 KiB。另有 32 KiB CCM 及别名，当前链接脚本不分配，未把别名重复计入空闲容量。复用 F407 的 ARMv7E-M 异常、浮点现场、权限和静态分区机制。支持 Standard 和 [Protected](PROTECTED.md)。QEMU 使用 F405 作为 M4F 代理，无法运行 G474 特有外设。

* examples/g474 无活动引脚，tests/simulation/g474 使用 256 轮抢占及通知检查。tests/hardware/g474 配置 PA0 模拟输入、PA2/PA3 串口、无引脚的 TIM1 和内部 FDCAN 回环。需要明确核对供电、参考电压、PA0 电压和串口连接。
* USART2 采用新式 ISR、RDR、TDR，DMA1 通道 1 对应 DMAMUX1 通道 0，使用 [ST 定义的请求号 27](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Inc/stm32g4xx_hal_dma.h)。传输源为内核中最多 64 字节的专用 SRAM 缓冲区，IRQ 11。此组合不支持 Tickless。
* TIM1 为 1 µs 基准，周期范围 1 到 65535 µs。显式分配 PA8 复用 6 才开放 CH1 与主输出使能。未接管死区、互补输出和制动信号。ADC1 使用 PA0/PA1 通道 1/2，同步 HCLK/2，先稳定内部稳压器再校准和使能。依据 [ST ADC LL 时序常量](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Inc/stm32g4xx_ll_adc.h) 留出延迟，等待有次数上限。实际采样时间、源阻抗和误差需上板测量。
* FDCAN1 采用 PCLK1 及时钟默认分频，固定消息 RAM 布局参考 [ST G4 FDCAN 驱动定义](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Src/stm32g4xx_hal_fdcan.c)。内部回环配置不占引脚。外部模式需要 PA11/PA12、独立收发器和匹配的网络时序。未验证 HSI 作为实车或工业总线时钟的适用性。
* tests/host/fixtures/g474.ioc 演示从外部 CAN 及 PWM 配置导入，默认全部停用。运行 python tests/host/platforms.py 仅对临时工程应用配置并编译，不连接硬件。

### G4 的双 Bank 地址边界

[RM0440 的 Flash 组织表](https://www2.st.com/resource/en/reference_manual/dm00355726-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=95)中，第 3 类器件启用 DBANK 时，Bank 2 从 0x08040000 开始。标称 128 或 256 KiB 的器件只有前 64 或 128 KiB 一定连续。在 `hardware.toml` 配置更大的镜像上限不能让空洞变为有效地址。按当前板的映射安排连续代码和应用分区，使用外部烧录程序时同样需要核实映射。

* 原生 `ss_driver_flash_read` 仍按工程容量和授权检查完整字。在上述型号上访问第一块以外的连续区前会读 OPTR，在双 Bank 模式返回 UNSUPPORTED。不会改写选项字节。单 Bank 的普通读取不代表其擦写几何已经适配。
* 打包的下载工具用复核过的 ELF 装载段最高端检查写入范围。普通程序即使预留的空间较大，只要没有写入空洞仍能使用。G474RCT6 的历史台架另外保留前 128 KiB 限制。这里没有增加任何更新选项字节的指令。
* [下载前检查](../tests/engineering/probe-g4-banks.json)用 Tcl 寄存器模型区分刚好到边界和越界，另有[三种容量的 ARM 构建](../tests/engineering/g474-banks.json)。测试没有接触实物。

## STM32H743ZIT6 · LQFP144

使用 [ST 数据手册 DS12110 §3.3.2](https://www.st.com/resource/en/datasheet/stm32h743zi.pdf#page=26) 中 H743 的容量与 [H743 CMSIS 定义](https://github.com/STMicroelectronics/cmsis-device-h7/blob/master/Include/stm32h743xx.h)。不能将同一数据手册中 H742 的 SRAM 规格套用到 H743。冷复位 HSI64，参考配置不改 SYSCLK 和 APB 分频。编译目标为 Cortex-M7、fpv5-d16、硬浮点、150 个外部向量槽，向量表按 1024 字节对齐。支持 Standard 和 [Protected](PROTECTED.md)。参考配置不依赖外部晶振。

|内存|基址|容量|用途|
|---|---|---:|---|
|ITCM|0x00000000|64 KiB|记录指令 TCM 边界，当前不放置代码|
|DTCM|0x20000000|128 KiB|可选主 RAM，仅用于无串口 DMA 的配置|
|AXI SRAM|0x24000000|512 KiB|默认主 RAM，内核、线程、应用分区和 DMA 暂存区|
|SRAM1|0x30000000|128 KiB|D2，可达性模型|
|SRAM2|0x30020000|128 KiB|D2，可达性模型|
|SRAM3|0x30040000|32 KiB|D2，可达性模型|
|SRAM4|0x38000000|64 KiB|D3，可达性模型|
|Backup SRAM|0x38800000|4 KiB|保留，不用于 DMA|

在 hardware.toml 顶级设置 ram_bank 为 "Main" 或 "DTCM"。选 DTCM 时同时把 ram_bytes 限制在 131072 以内。默认不把其它内存域、别名和板外存储器计入主 RAM。ss port inspect 和两个图形宿主提供可达性表。按照 [ST 关于不同 DMA 控制器及数据缓存的说明](https://community.st.com/t5/stm32-mcus/dma-is-not-working-on-stm32h7-devices/ta-p/49498) 处理 DMA1/2、BDMA、MDMA。可达性表只描述芯片总线和 SDK 保留限制，保留原有 DMA1 Stream0 的 USART2_TX 路由，使用 [DMAMUX 请求号 44](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Inc/stm32h7xx_hal_dma.h)。原生通用总线还可分配 DMA1/2 和 [BDMA](STM32_BUSES.md#h743-的-bdma) 独立缓冲区，SDMMC1 支持可选 IDMA。MDMA 尚未提供通用传输 API。

### 缓存与地址一致性

icache 和 dcache 分别控制一级指令和数据缓存，缺省为 false。examples/h743 显式启用两者。最低前提为冷启动、无其它启动代码留下的脏缓存。初始化检测缓存组数、四路结构及 32 字节缓存行。依据 [PM0253 表 17](https://www.st.com/resource/en/programming_manual/pm0253-stm32f7-series-and-stm32h7-series-cortexm7-processor-programming-manual-stmicroelectronics.pdf#page=35) 匹配默认区和 MPU 区属性，代码为 WT，SRAM 为 WBWA。应用数据和栈保护区仍设为禁止执行。

DMA 事务的有效负载长度和缓存维护覆盖范围分开计算。单独保留对齐的 64 字节暂存区。发送前整行写回至一致点，屏障后才能交给 DMA。接收维护原语在移交前执行整行写回并失效，确认硬件停机后再次失效。该接收原语已做模型测试，当前 UART RX 使用轮询。不能对任意未对齐的用户地址直接取整并失效，否则会影响其它对象。参考 [AN4839](https://www.st.com/resource/en/application_note/an4839-level-1-cache-on-stm32f7-series-and-stm32h7-series-stmicroelectronics.pdf) 和 [Arm Cortex-M7 缓存接口](https://arm-software.github.io/CMSIS_6/main/Core/group__Dcache__functions__m7.html)。实际缓存一致性仍待使用逻辑分析仪和循环校验数据验证。

### 外设与仿真

tests/hardware/h743 使用串口 DMA、TIM1 计数及 FDCAN1 内部回环。FDCAN 使用 H7 的可编程消息 RAM 布局。FDCAN1 和 SDMMC1 共用 PLL1Q，HSI64 经 M=10、N=50、Q=10 得到 32 MHz。若存在其它 PLL 所有者或频率不符，拒绝初始化。SDMMC1 默认禁用，候选为 PC8、PC12、PD2，单线 200 kHz。识别模式仅接受 0、8、13、41、55 号识别或状态命令。启用[分步扇区读取](SD_READ.md)后改为独占只读，禁止应用直接提交卡命令。供电、外部上拉、卡检测和时钟稳定条件应先行确认。时钟选择见 [ST RCC LL 定义](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Inc/stm32h7xx_ll_rcc.h)，卡接口见 [ST SDMMC LL 定义](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Inc/stm32h7xx_ll_sdmmc.h)。

[QEMU MPS2-AN500](https://www.qemu.org/docs/master/system/arm/mps2.html) 是独立的 Cortex-M7 代理平台。测试镜像代码和 RAM 分别位于 0x00000000 和 0x20000000，测试构建依据这一映射重算分区、栈和证明输入。独立检查器从命令行选择的构建类别重新推导地址，核对镜像中的仿真标识和 HEX 入口。M7 仿真不开缓存，不模拟 STM32 的 RCC、DMA 或内存时序。硬件入口只接受目标构建类别。

### H743 外接 SDRAM 试算和启用

在硬件页添加试算，或把 [测试输入](../tests/host/fixtures/sdram.toml) 中的 `[sdram]` 表加入 H743 工程的 hardware.toml。测试值只用于演示，实际参数须来自所选 SDR SDRAM 及其温度等级、板级时钟范围和布线。保存前 CLI 和两个编辑器共用 SS210 检查。可按下列顺序复核。

```powershell
ss validate . --json
ss port inspect . --json
ss port generate .
Get-Content .ss/port/sdram.json
```

试算针对默认映射、单颗器件、单个 Bank、复位 64 MHz 或显式选择的 FMC 输入、分频 2 或 3。第 1 和第 2 个 Bank 的控制器地址分别为 0xC0000000 和 0xD0000000。rows 和 columns 分别是行、列地址位数，width 是数据位宽。容量以字节表示，计算式为 `2^(rows + columns) × internal_banks × width / 8`。计算结果不代表封装已引出足够引脚。控制器地址和共享字段见 [ST RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和 [ST FMC 配置代码](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Src/stm32h7xx_ll_fmc.c)。

- max_clock_hz 要满足所选 CAS 与器件速度等级。选取标称频率仅适用于试算，评审时还须覆盖时钟公差。
- startup_us 为启用时钟后等待时间，tmrd_clocks 为装载模式寄存器后的周期数。其余最短时间用 ns，换算为 SDCLK 时向上取整。cycles 按 tMRD、tXSR、tRAS、tRC、tWR、tRP、tRCD 排列。tRC 覆盖 tRFC 和 tRAS 与 tRP 之和。tWR 还受 [FMC_SDTR 约束](https://community.st.com/ysqtg83639/attachments/ysqtg83639/stm32-mcu-products-forum/58237/1/RM0433.pdf#page=863)。
- refresh_window_us 和 refresh_cycles 应取自温度范围内最严格的刷新窗口及其刷新次数。使用完整分式向下取整每次刷新间隔，再扣除 20 周期。检查 [FMC_SDRTR 计数下限与冲突值](https://community.st.com/ysqtg83639/attachments/ysqtg83639/stm32-mcu-products-forum/58237/1/RM0433.pdf#page=866)。样例 64 ms、4096 次、32 MHz 对应 COUNT=480。减半窗口得到 230。
- sdcr_mask_value 和 sdtr_mask_value 每项为掩码和写入值，两项依次对应 Bank 1、2。Bank 2 仍使用 Bank 1 的公共位。sdrtr_count 为未移位计数。命令按时钟启用、上电等待、全部预充电、连续 8 次自动刷新、装载模式寄存器、设置刷新计数的顺序执行。模式为顺序访问、突发长度 1、单次写。一个步骤失败立即终止。

#### 启用 H743 的原生控制器

仅填写 `[sdram]` 仍只会试算。默认不会驱动任何板外信号。使用 Standard 平坦内存模式，启用设备权限。LQFP144、176 和 208 的 H743 配置共用经核对的 A 至 G 端口 AF12 子集。LQFP100 缺少地址线。支持一颗 8 或 16 位器件，Bank 1 或 2，未启用 32 位布线、双器件、异步 SRAM/NAND、地址重映射、动态自刷新或 DMA。外接容量不加入链接、堆或线程栈，`linked_bytes` 始终为 0。

1. 在 SSStudio 的硬件页添加试算，按器件数据手册填写几何、刷新周期、额定时钟和时序。按所选 Bank 连接 SDNE/SDCKE，核对 SDNWE 候选 PA7 或 PC0。外部上电必须先由板级电路保证。使用 CLI 可在 `ss port generate` 导出的 `sdram.json` 查 `pin_choices`。没有完整映射时该项为空。器件时序不从 IOC 的裸引脚推断。
2. 选择所有者、起始字节和长度，按需要开启写权限，点“填入 FMC 接线与权限”。只修改草稿。手工配置时将每一个候选信号绑定到恰好一个引脚，列入同一 `[[devices]]` 的 `pins`，指定 `name = "FMC"` 和 `settings = { init = 1 }`。在应用 `permissions` 中填写例如 `{ device="FMC", rights=["read","write"], first=0, last=4095, exclusive=true }`。连续字节区间含首尾，大小为整字倍数，不能跨权限段。
3. 运行 `ss validate`、`ss build`、`ss verify`。HCLK 是默认内核时钟，也可选择 PLL1Q、PLL2R、PER。规划使用 FMC 输入频率，不把 CPU 主频直接当成 FMC 时钟。时钟树与 SDRAM 的 `tolerance_ppm` 取较大值，未声明时按标称值计算。最短时序使用高端频率，刷新间隔使用低端频率。适配器上限 FMC 200 MHz，SDCLK 100 MHz，具体器件、管脚负载和电源条件可要求更低。可选 `read_pipe` 取 0..2，`read_burst` 取 0 或 1。
4. 在拥有 FMC 的线程使用 `ss_driver_sdram_read_word`、`ss_driver_sdram_write_word`，或 Rust 的 `Device::sdram_read_word`、`Device::sdram_write_word`。偏移相对 Bank 起点，按 4 字节对齐。批量使用 `ss_driver_sdram_window`，传入权限位、栈上的偏移及长度，成功后取回起始地址。Rust 的 `sdram_window` 有相同约束。实际外部访问在应用上下文中执行，范围检查不会将 Standard 变成硬件隔离。应用应自行串行化共享访问。直接地址的使用期、重启后的旧数据和总线异常由集成方管理。

[启动实现](../platform/stm32/src/sdram/fmc.rs) 在应用运行前检查时钟源、门控和默认映射，禁止重置已接管的控制器。写入控制与时序后检查读回。H743 对应 CMSIS 的 SDSR 提供模式和刷新错误位，命令间按至少 256 个 SDCLK 留出有界等待，覆盖连续 8 次刷新各 16 周期。等待使用核心频率高端和 SDCLK 低端的比值，不依赖 SysTick 或 DWT。命令执行的硬件完成情况仍需目标验证。启动失败沿用板级初始化失败路径。Protected 拒绝直接映射，尚无外部内存分区、缓存属性及总线故障隔离契约。

[ARM 构建](../tests/engineering/fmc-build.json) 核对 C/Rust、两个 Bank、8/16 位、复位与 PLL2R 四种组合，覆盖 19 个初始化字段的制品变异。[M7 仿真](../tests/engineering/fmc-words.json) 用内部数组和测试窗口替身执行 SDK 字读写。实际 PCB 的地址线、数据完整性、刷新保持、复位和温度范围待集成验证。本轮无外接 SDRAM 实物读写。

## 既有实验平台

以下资料保留既有非 Cortex-M 实验配置和复现实验入口。本轮平台验收只覆盖前文所述的 Cortex-M 范围。

### ESP32-C3 实验裸机

```powershell
. .\scripts\env.ps1
.\scripts\setup-esp.ps1 -Packages esptool,qemu-riscv32,riscv32-esp-elf
rustup target add riscv32imc-unknown-none-elf
ss doctor
ss build examples/esp32c3
ss verify examples/esp32c3
ss test examples/esp32c3
ss verify examples/esp32c3 --simulation
python tests/host/esp.py
```

Windows x64 默认使用 D:\Tools\Environment\Espressif。设置 SS_TOOLS 可替换父目录，SS_ESP_TOOLS 可指定运行时工具子目录。脚本使用 CPython 3.14 以及独立 venv，按 [IDF 工具清单](https://github.com/espressif/esp-idf/blob/v5.5.2/tools/tools.json) 固定交叉 GCC 和 Espressif QEMU，下载项带 SHA-256。esptool 5.1.0 仅用于版本查询和离线 elf2image。生成镜像和测试都不打开设备。其他主机需自行提供同版本工具，可指定 SS_ESPTOOL、SS_ESP_RISCV_GCC 与 SS_ESP_QEMU_C3。仿真要求 QEMU 含 esp32c3 机型。

- 使用同一个 Rust CoreState 和 RV32 整数异常入口。单核、可信 M 模式、不需要原子读改写扩展。硬件配置的 40 MHz 表示参考晶振，CPU 实际频率、Flash 芯片及启动状态尚待确认。静态线程支持睡眠、抢占、退出、时间片、应用内通知、固定预算和时间窗。端口连接、服务、扩展库、引脚驱动、PMP、动态配置和 Protected 未开放。
- 入口 0x40380000，IRAM 前 128 KiB 存放指令，对应数据别名 0x3fc80000 至 0x3fc9ffff。DRAM 从 0x3fca0000 起使用 128 KiB，顶部保留 16 KiB 异常栈。保持两个物理区无重叠。参考 [C3 技术手册](https://documentation.espressif.com/esp32-c3_technical_reference_manual_en.pdf#page=94) 和 [寄存器定义](https://github.com/espressif/esp-idf/tree/v5.5.2/components/soc/esp32c3/register/soc)。
- 通过 TIMG0 T0 以 40 分频计时，使用中断矩阵第 32 个源（从 0 编号）和 CPU 中断 1。异常过程中屏蔽嵌套。按 [QEMU C3 模型](https://github.com/espressif/qemu/blob/esp-develop-9.2.2-20250817/hw/riscv/esp32c3.c) 测试。等待通知时，低优先级线程在连续 440 万条循环指令内无系统调用，时钟仍须使高优先级线程恢复。系统调用临近返回时也检查已锁存的闹钟，防止屏蔽中断期间的事件在模拟器中滞留。长关中断区可能合并闹钟，不能从此测试得出最坏时延。
- 校验器逐项解码 32 个入口跳转、ELF 程序头、线程表和稀疏 HEX。HEX 为 RAM 装载地址。BIN 为 [Espressif ROM 格式](https://docs.espressif.com/projects/esptool/en/latest/esp32c3/advanced-topics/firmware-image-format.html)，含两段、校验字节、摘要。两个段的内容必须逐字节等于 ELF。报告分别计算 ROM 文件、IRAM 和 DRAM。摘要只检测一致性。
- 仿真先直接加载 ELF，再经芯片模型的 ROM 从临时 2 MiB Flash 模型加载 BIN。测试程序需在 SS_SIMULATION 条件下调用 ss_arch_simulation_end。两份 UART0 输出分别存入 .ss/simulation/qemu-ram.log 和 qemu-rom.log。普通构建不会通过 UART 写诊断，未接管无线、看门狗、eFuse 或板级电源。测试结束后终止本工具启动的仿真子进程。固件文件不能直接作为通用量产镜像。实板烧录、监控和调试命令拒绝实验机型。

### ESP32-S3 实验裸机

```powershell
. .\scripts\env.ps1
.\scripts\setup-esp.ps1
ss doctor
ss build examples/esp32s3
ss verify examples/esp32s3
ss test examples/esp32s3
ss verify examples/esp32s3 --simulation
ss port new D:\Work\s3_demo --mcu ESP32S3 --level arch
ss port test D:\Work\s3_demo
```

使用 [esp-rs Rust 1.100.0.0](https://github.com/esp-rs/rust-build/releases/tag/v1.100.0.0) 的 Xtensa 编译器及随附源码直接构建 core 和 compiler_builtins。工具包位于独立 Espressif 子目录，避免替换桌面与 ARM 使用的 Rust。Windows 脚本不需要通过 MSVC 编译主机构建脚本。CLI 可读取 SS_ESP_RUSTC、SS_ESP_SYSROOT、SS_ESP_XTENSA_GCC、SS_ESP_XTENSA_OBJCOPY 和 SS_ESP_QEMU_S3。toolchain.json 记录版本和两个目标库的 SHA-256。

系统调用采用窗口 ABI，适配器先建立栈帧，再使用 a7 表示操作，a2 至 a4 表示参数，通过 a2 返回结果。使用专有扩展的应用不在本配置范围内。运行前检查 RAM、时钟和启动路径，参见 [多核说明](MULTICORE.md) 及 [S3 系统寄存器](https://documentation.espressif.com/esp32-s3_technical_reference_manual_en.pdf#page=828)。仅提供 RAM 装载镜像，参考 2 MiB Flash 不表明目标板实际容量。物理烧录入口禁用。建议在包含空格的测试目录先运行 `python tests/host/esp.py`，它还覆盖 C3，需要两个目标的工具。

## Armv6-M 的 CPU 参考目标

`QEMU_NRF51` 采用 [QEMU 10.0.2 的 nRF51 模型](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/nrf51_soc.c)，使用 16 MHz、零地址的 256 KiB 代码区、0x20000000 起始的 16 KiB RAM 和 32 路外部中断槽。`ARM_M0PLUS_REF` 复用该内存图，用 Cortex-M0+ 编译器选项，在 [microbit](https://www.qemu.org/docs/master/system/arm/nrf.html) 的 Cortex-M0 模型做指令集代理测试。两者均无引脚和设备映射，禁止通过这两个参考配置启动实板烧录或调试。转到具体芯片时需完成真实时钟、引脚、向量表和板级驱动适配。

[启动和异常入口](../arch/arm/entry_v6m.S) 不重定位向量表，预留未实现的系统异常。线程使用 PSP，异常使用独立 MSP。进入 PendSV 后先检查栈范围与哨兵，保存 R4 到 R7，再用这四个低寄存器中转 R8 到 R11，最后保存 EXC_RETURN。恢复顺序相反。异常入口只使用 PRIMASK，不依赖 BASEPRI 或浮点。HardFault 使系统停机，不能在这些配置下承诺应用级硬件隔离与恢复。

[公共调用入口](../arch/arm/syscalls.S) 在 Thumb-1 上借用 R0 装载调用号并移入 R12，临时成对保存和还原 R0、R1。SVC 触发前 SP 已还原，调用参数仍为 R0 至 R3。若被抢占，额外 8 字节临时栈也要计入线程栈深。调用入口为 12 字节，Thumb-2 仍为 8 字节。独立复核器按目标检查指令、返回方式、保留向量和线程退出地址。

```powershell
rustup target add thumbv6m-none-eabi
ss new counter m0
ss test counter
ss verify counter --simulation
ss new bridge m0plus
ss test bridge
python tests/host/thumb.py
python tests/host/target_timing.py
```

C 示例只有低优先级线程写入活动计数，使用原子加载和存储，未要求 Armv6-M 提供原子读改写指令。Rust 示例通过事件与有界队列交换序号。对于依赖原子 CAS、复杂同步或特定设备的扩展，需单独评估目标支持。

## Cortex-M 参考目标

`ss catalog` 的 `cpu_reference` 标记只提供指令集、异常和定时器的实验环境。它们没有板级引脚、烧录计划或硬件计时结论。CPU 列是编译选项，执行列给出 QEMU 实际使用的内核。

| 配置 | 编译 CPU | 执行 | 代码起点 / KiB | 数据起点 / KiB | 外部 IRQ |
| --- | --- | --- | --- | --- | --- |
| QEMU_NRF51 | M0 | microbit M0 | 0 / 256 | 0x20000000 / 16 | 32 |
| ARM_M0PLUS_REF、ARM_M1_REF | M0+、M1 | microbit M0 代理 | 0 / 256 | 0x20000000 / 16 | 32 |
| QEMU_AN505 | M33 | mps2-an505 M33 | 0x10000000 / 512 | 0x30000000 / 32 | 124 |
| ARM_M23_REF、ARM_M35P_REF | M23、M35P | mps2-an505 M33 代理 | 0x10000000 / 512 | 0x30000000 / 32 | 124 |
| QEMU_AN547 | M55 | mps3-an547 M55 | 0 / 512 | 0x20000000 / 512 | 128 |
| ARM_M52_REF、ARM_M85_REF | M52、M85 | mps3-an547 M55 代理 | 0 / 512 | 0x20000000 / 512 | 128 |

范围和中断数按 QEMU 10.0.2 的 [nRF51](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/nrf51_soc.c)、[MPS 模型](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/mps2-tz.c#L1215-L1348)与 [SSE](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/armsse.c#L927-L955) 选择，代码容量沿用工具中的 flash_bytes 名称，包括使用 TCM 的模型。代理仅覆盖公共指令与在该模型上实际走过的异常路径，不能说明目标芯片存在相同的扩展、外设、存储或时序。计时示例按配置标称频率调整假设，未校准虚拟机的墙钟。

Armv8-M 以安全状态单域启动，使用独立主栈和线程栈下限。在调度时写入并回读所选线程的 PSPLIM。M23 使用基线指令集，不启用浮点。主线使用单精度标量浮点和独立的 SecureFault 入口，向量位置参考 [CMSIS 启动模板](https://github.com/ARM-software/CMSIS_6/blob/main/CMSIS/Core/Template/Device_M/Source/startup_Device.c)。M52、M55、M85 的 C 编译禁用 MVE，Rust 使用兼容的标量目标。尚未支持 MVE 上下文、TrustZone 跨域切换及这些参考配置的 MPU 隔离。

```powershell
rustup target add thumbv6m-none-eabi thumbv8m.base-none-eabi thumbv8m.main-none-eabihf
ss new dual m33
ss test dual
ss verify dual --simulation
ss port new timers --mcu QEMU_AN547 --level arch
ss test timers
python tests/host/cortex_models.py
python tests/host/target_timing.py QEMU_AN505 QEMU_AN547 ARM_M23_REF
```

[上下文测试](../tests/host/cortex_models.py)对每个配置构建普通和仿真固件，在实际模型上执行 256 轮。每次生成的仿真映像还要经过三次属性不一致的拒绝测试。[周期任务测试](../tests/host/target_timing.py)会校验两条时限的条件证明，运行 16 帧，独立复核两个映像。测试均不接触实板。

## 紧凑 STM32F4 的移植边界

同一个 F4 寄存器适配器能搭配多套封装、内存和时钟资料。F415/417 复用 F405/407 的已列驱动。F401/411 使用各自的时钟规则，主 SRAM 容量按订货号确定，不列出 CCM。F401 的 CPU 上限为 84 MHz，F411 为 100 MHz。APB1 上限分别是 42 MHz 与 50 MHz。时钟计划在开启 PLL 前写入双位 VOS，在 PLL 锁定和 VOSRDY 后切换。未提供供电保证时 Flash 等待周期按 16 MHz 档保守取整，明确最低 2700 mV 后用 30 MHz 档。参考 [RM0368](https://www.st.com/resource/en/reference_manual/rm0368-stm32f401xbc-and-stm32f401xde-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和 [RM0383](https://www.st.com/resource/en/reference_manual/dm00119316-stm32f411xe-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf)。

例如 8.192 MHz HSE 输入可取 M=8、N=375、P=4、Q=8，产生 96 MHz 系统时钟和 48 MHz SDIO 输入。该解适用于已确认外部晶体和供电的 F411RCT6。F411 的 PLLI2SM 可独立设置。F401 仍共享主 PLL 的 M。小封装 用户要按完整订货号导入，不应套用大封装的布线。

```powershell
ss new lab minimal --mcu STM32F411RCT6
ss vendor --mcu STM32F411RCT6 --json
ss assess lab --json
ss build lab
ss verify lab
ss flash lab --adapter cmsis-dap
```

最后一条是演练。实际下载前还要核对原理图、板卡供电、目标和探针。调试端能识别内核、器件组和容量，不能区分共享器件 ID 的封装和板卡。ST-Link 和 CMSIS-DAP 的烧录命令均在写入前检查身份与保护状态，不改选项字节。脚本按静态配置和额定容量限制 ELF 装载范围。未授权不要执行下载。

F401/411 开放 ADC1、SPI1 至 3、I²C1 至 3、USART1/2/6、TIM1 至 5 和 TIM9 至 11 的已有子集，实际以引脚、实例和所选工作模式为准。无 PB11、CAN、DAC、USART3 或高级定时器 TIM8。48 脚 UFQFPN 不提供此处的 SDIO 接线。主机检查覆盖[资料核对](../tests/engineering/variant-compact-sources.json)、[时钟及上限](../tests/engineering/compact-clocks.json)、[编译与制品](../tests/engineering/variant-compact.json)、[下载脚本模型](../tests/engineering/probe-models.json)。新型号未上板。原 F407 的外设和耗时记录不转移。

另外，F401V 的 SPI4 经 PE 组引出。F411 的 V、R、CU 封装可使用 SPI4 和 SPI5。参见 [F401xD/E 数据手册](https://www.st.com/resource/en/datasheet/stm32f401re.pdf) 和 [F411xC/E 数据手册](https://www.st.com/resource/en/datasheet/stm32f411re.pdf)。工具在 `silicon.toml` 的共享寄存器布局上增加型号专用实例，在 `variants.toml` 指定适用范围，单独核对 `pads.toml`、`streams.toml`。例如 F411 可给 SPI4_RX 选 DMA2 Stream 4 通道 4，F401 没有这个组合。F407 继续只提供 SPI1 至 3。

可使用 [F411 示例 IOC](../tests/host/fixtures/f411-spi.ioc) 测试 `ss assess board.ioc --enable SPI5 --json`。其中的硬件 NSS 绑定 PB1。SSStudio 另测了同一脚的软件 CS 选择。时钟、引脚和配置可行时，仍须检查实际链接布局。初次 F401VET6 的 Rust Protected DMA 工程从 128 KiB 起步，32 KiB 应用分区使系统可用空间只剩 96 KiB，链接报告 kernel flash overlaps application。两份 Protected DMA 样本仅在离线编译中明确分配 256 KiB 后通过，未放宽 MPU 对齐、O0、禁 LTO 或最终制品检查。部署前按实际器件和其他保留区域确定可用范围。

[全型号核对](../tests/engineering/spi-f4-sources.json)、[独立代码生成及 IOC](../tests/engineering/spi-f4-import.json) 和 [六份 ARM 产物复核](../tests/engineering/spi-f4.json) 不包含物理传输测量。

## STM32C031、C071、G071

这三组采用 Armv6-M 的 Standard 入口。型号选项来自[封装表](../platform/stm32/variants.toml)。最小工程保留复位时钟。可按下列方式创建和试算。

```powershell
ss new small minimal --mcu STM32C071FBP6
ss assess small
ss build small
ss verify small
ss new demo minimal --ioc board.ioc --enable USART1,I2C1 --endpoints I2C1=0x3c --owner blink --preview
```

最后一条仅适用于具有匹配引脚的 IOC。确认供电、设备和时钟后，把 `--preview` 换成 `--review <摘要>`。Cube 省略 SYSCLK 源时，只有能交叉核对 HSI 和系统频率的紧凑型号才提出内部时钟假设。检查导入摘要中的遗漏及假设。SysTick、向量、RCC 由 SSRTOS 统一维护。

- 在 SSStudio 的硬件页可用 48 MHz HSI 或 G071 的 64 MHz PLL 预设。C031/C071 复位为 HSI48 ÷ 4。显式 HSI 配置支持 `options.hsi_div`，C0 提供 `hsiker_div`，C071 另有 `sys_div`。两组 APB 字段反映同一个硬件分频器。时钟树按 [RM0490](https://www.st.com/resource/en/reference_manual/dm00781702-.pdf)、[RM0444](https://www.st.com/resource/en/reference_manual/rm0444-stm32g0x1-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和 [G071 数据手册](https://www.st.com/resource/en/datasheet/stm32g071kb.pdf) 的保守工作范围静态生成。C0 低于 48 脚时 HSE 与 LSE 共用 PC14/15，不得同时用。较大封装的 HSE 方案要求 PF0/1，启动只读检查 HSE_NOT_REMAPPED。G071 的小封装没有这组 HSE 脚。复用 RTC 时不重置备份域。
- USART、SPI、I²C 和 TIM 沿用共享 IP。GPIO 中断使用分离的上升和下降挂起位。I²C 的事件、错误共用一条向量。多个设备争用同一中断向量时应改用轮询或换实例。仅在明确提供边沿的情况下启用 EXTI。USART1 可在顶层 `remap = ["PA9","PA10"]` 中分别指定重映射到 PA11、PA12。20/28 脚封装的 PA9、PA10 自动走该路径。C071 TSSOP20 的 PB3 至 PB6 共用一个物理脚，PB7 与 PB8 同样互斥。核对板上 UCPD、启动脚和外接上拉。
- 这里的 MPU 器件描述不能替代受保护异常入口和预算时钟适配。三组仅支持 Standard。QEMU microbit 仅复验 Armv6-M 公共 CPU 路径，最多 16 KiB RAM，不模拟板上 STM32 外设、精度或时延。
- [44 个订货号](../tests/engineering/variant-m0.json)分别编译了初始化、UART 中断接收与最后一个 Flash 字读取，另有[组合工程](../tests/engineering/compact-import.json)、[资料摘要](../tests/engineering/variant-m0-sources.json)、[生成器](../tests/engineering/port-compact-model.json)和[下载脚本模型](../tests/engineering/probe-compact.json)。型号 ID 参考 [AN2606](https://www.st.com/resource/en/application_note/cd00167594-stm32-microcontroller-system-memory-boot-mode-stmicroelectronics.pdf)。实际下载需支持对应芯片的 OpenOCD 和正确板级接线。识别、编译和 Tcl 模型均没有增加实物验证范围。
- 本轮输入包含 ST 的 [G0 CMSIS 设备头文件](https://github.com/STMicroelectronics/cmsis-device-g0/tree/7c77b7cbcee497dfbb5cc08f9562a80515e78013)和 [G0 LL/HAL 声明](https://github.com/STMicroelectronics/stm32g0xx-hal-driver/tree/289ef6c8ff0922878e99d253f29be76851f8f28e)。分析使用本地副本，SDK 不附带这些包或 CubeMX 数据库。

### 同一驱动原型下的 G4 和 H7 订单型号

| 芯片族 | 原型 | 芯片选择和限制 |
|---|---|---|
| [G473](https://www.st.com/resource/en/datasheet/stm32g473re.pdf)、[G483](https://www.st.com/resource/en/datasheet/stm32g483re.pdf)、[G484](https://www.st.com/resource/en/datasheet/stm32g484re.pdf) | G474 | G473 提供 B、C、E 密度，G483 与 G484 仅 E。覆盖 48 脚 LQFP／UFQFPN 及 64、80、100、128 脚 LQFP。前两系列没有 HRTIM1。连续 RAM 上限 96 KiB。小容量双 Bank 的 Flash 边界见上文。 |
| [H750](https://www.st.com/resource/en/datasheet/stm32h750vb.pdf) | H743 | V、Z、I 封装，严格按 B 密度 128 KiB 片内 Flash。无单独扇区供片内维护写入。不依赖外部存储启动。 |
| [H753](https://www.st.com/resource/en/datasheet/stm32h753zi.pdf) | H743 | V、Z、I、B 封装，I 密度 2 MiB。两种 H7 的 V 封装均不开放本适配所用的 SPI5、QUADSPI、FMC 引脚组。 |

`variants.toml` 的 `extends` 只复用已审核原型的引脚、IP 和约束，仍需明确可订购的封装和容量。新行有自己的 CMSIS 定义，并核对系列头文件实际选择的设备文件。同一头文件的寄存器检查覆盖不同封装上所需的实例并集。选择本机 CMSIS 目录时，已建模型号用该表精确选头，避免 F103C8 和 F401 等同密度组成员在文件名模式匹配时漏选。

[资料核对](../tests/engineering/variants-9b.json)覆盖 149 个订货型号。两种 128 KiB 型号的 [USART1 构建](../tests/engineering/variants-new-small.json)对照 Standard 与 Protected。另有 [7 个混合 HAL/LL 工程](../tests/engineering/vendor-9b.json)核对实际参与编译的设备头、API 调用和不兼容模式拒绝，以及[离线探针模型](../tests/engineering/probe-9b.json)。这里没有实板结论。实际烧录先确认器件丝印、供电和存储布局，不能仅凭调试端口的器件族 ID 推断板型。

### H742 的非连续 SRAM

[DS12110 表 7](https://www.st.com/resource/en/datasheet/stm32h742zi.pdf#page=54)列明 H742 和 H743 的不同内存图。H742 的 G、I 密度可选 V、Z、I、B 封装，使用 H743 的外设实现。主 RAM 在 0x24000000，容量 384 KiB，结束地址不含 0x24060000。DTCM 仍为 128 KiB。D2 分别在 0x30000000 和 0x30020000 提供 32、16 KiB，两者间有空洞，没有 SRAM3。SRAM4 为 64 KiB。备份 RAM 不参与一般分配。

在 H742ZIT6 上生成工程时使用 `ram_bytes = 393216` 或更小的主 RAM 预算。默认 AXI DMA、DMA2D、SDMMC IDMA 和串口中转都服从较小的范围。BDMA 仍使用 SRAM4。选择模板后可在硬件页检查分区。见[设备输入](../tests/engineering/variants-9c.json)、[对照方法](../tests/engineering/h742_memory.py)、[构建结果](../tests/engineering/h742-memory.json)和[下载前模型](../tests/engineering/probe-9c.json)。本项仅验证生成器、编译、寄存器模型与制品。

### G4 先按芯片类别选择内存和 DMA

[RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)
中三类 G4 的外设并不相同。下表只列这次增加的订货号。引脚按订货号与封装过滤，缺少 TIM5 的五个子系列使用 TIM2。用 `ss assess --mcu STM32G431RBT6` 查适配能力、小型模板和限制。当前移植要求经过验证的硬件预算比较通道。单有 MPU 和足够的向量表长度还不够。

| 子系列 | 类别 | 主 SRAM / CCM | DMA1 + DMA2 | 片内 Flash 服务 |
|---|---|---|---|---|
| [G431](https://www.st.com/resource/en/datasheet/stm32g431rb.pdf)、[G441](https://www.st.com/resource/en/datasheet/stm32g441kb.pdf) | 2 | 22 / 10 KiB | 6 + 6 | 读 |
| [G471](https://www.st.com/resource/en/errata_sheet/dm00500968-stm32g471xx473xx474xx483xx484xx-device-errata-stmicroelectronics.pdf) | 3 | 96 / 32 KiB | 8 + 8 | 双 Bank 限制同 G474 |
| [G491](https://www.st.com/resource/en/datasheet/stm32g491re.pdf)、[G4A1](https://www.st.com/resource/en/datasheet/stm32g4a1re.pdf) | 4 | 96 / 16 KiB | 8 + 8 | 读 |

例如 USART2 RX 在 G431 上选 `dma_rx_slot=9`，对应 DMA2 Channel1，选择器 26，DMAMUX1 输入通道的寄存器序号为 6。逻辑槽 7、8、15、16 不存在。配置器、IOC 和 SSStudio 使用相同的候选表。DMA 中转区使用连续主 SRAM。第 9d 阶段仅启用 22 KiB，G431K6T6 的 USB CDC 工程使用 25,344 B Flash 和 20,920 B 主 RAM。下节的连续布局扩展到 32 KiB，旧工程按原 `ram_bytes` 继续工作。

见 [215 个订货号的输入核对](../tests/engineering/variants-9d.json)、[USART1 和 Flash 读](../tests/engineering/variants-new-g4.json)、[六份联合 DMA 制品](../tests/engineering/g4-dma.json)与[下载前脚本的模型](../tests/engineering/probe-9d.json)。这些均为离线结果。片内写服务的限制与探针下载应用程序分开处理。

### G4 的第二种预算定时器

对照 [RM0440 的通用定时器与 CCR1](https://www.st.com/resource/en/reference_manual/dm00355726.pdf#page=1390)、[G491 的 TIM2](https://www.st.com/resource/en/datasheet/stm32g491re.pdf#page=34)和安装的 CMSIS 头文件核对 32 位计数器、比较寄存器、中断、复位与时钟。在 G431、G441、G471、G491、G4A1 上，Protected 选择 TIM2 的通道 1 和外部 IRQ 28。Standard 仍可分配 TIM2。其余已支持的 G4 Protected 工程保留 TIM5。比较中断始终在同一优先级，预算算法、内核和 MPU 实现未变化。

```powershell
ss assess --mcu STM32G491RCT6
ss new instrument protected_app --mcu STM32G491RCT6
ss build instrument
ss verify instrument
```

配置文件里即使只是列出 TIM2 或把 IRQ 28 分配给别的设备，也会得到 SS205。请调整设备和引脚，不能只移除 irq 字段后复用该定时器。核查 `image.json` 的 `time_enforcement`、编译选项和向量表。[四份实编对照](../tests/engineering/budget-binding.json)验证了配置冲突、编译选项漂移和中断向量互换会被拒绝。模型证明、交叉编译和链接复核均不涵盖硬件中断延迟、引脚或真实总线负载。实际项目还需复核系统时钟与中断负载。

### G431 和 G441 的连续 RAM 与小型 Protected 示例

[RM0440 第 89 页](https://www.st.com/resource/en/reference_manual/dm00355726.pdf#page=89)给出 CCM 在系统总线上的别名。类别 2 的 SRAM1、SRAM2 共 22 KiB，其后是 10 KiB 的 CCM 映射。SSRTOS 只链接 0x2000_0000 至 0x2000_7fff 这一份，最后 10 KiB 从 0x2000_5800 开始。唯一的内存区域可供 DMA1/2 使用。禁止把 0x1000_0000 当另一块物理内存重复分配或作为 DMA 地址。开启硬件奇偶校验时，集成方需按 RM0440 检查启动期写入与首次读取顺序，重启时不可假定未初始化区有效。

```powershell
ss new small protected_small --mcu STM32G431K8T6
ss build small
ss verify small
ss assess small
```

用 [小型 C 模板](../examples/protected_small/system.toml) 从一个 2 KiB 线程栈、4 KiB 应用 RAM 和 4 KiB 应用 Flash 开始。内核侧仍保留完整的异常栈，编译保持 O0 和禁 LTO。默认模板只操作内核 API，不接管任何引脚。增加设备前先核对分区和链接余量。对于 32 KiB Flash 的 G431x6，已有真实 SS503 超量记录，SSStudio 和 CLI 不推荐该模板。仍可在 Standard 下使用，也可独立尝试自定义配置。导入器不会自动更改模式。移植资格、配置可生成、镜像验证和实物状态分开报告。

[ARM 交叉构建和拒绝记录](../tests/engineering/g4-ccm.json)中，G431K8T6 和 G441RBT6 这份小型示例各占用 Flash 54,358 字节、预留 RAM 21,480 字节。G431K6T6 可构建 Standard 控制环和 CDC 示例，对应的 Flash 用量分别为 18,573 和 25,344 字节。结果只针对记录中的二进制和设置，尚未在这些板卡上验证内存访问和外设行为。
