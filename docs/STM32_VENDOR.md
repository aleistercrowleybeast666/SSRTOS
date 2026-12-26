# 从 Native 逐个切换到 STM32Cube HAL 或 LL

先用 `ss assess <工程目录> --json` 查看配置。默认使用原生 Rust 驱动。若要保留厂商调用，先按物理实例选择后端，同一控制器的不同名字共享所有权。程序不自动改后端或降低保护级别。可选项见 `ss vendor --mcu STM32F407VET6 --json` 或 `ss vendor <工程目录> --json`。目录里显示的扩展能力仍需本地固件包、有效配置和链接验证。

## 原生 Rust 驱动与 STM32Cube HAL/LL 分层架构

SSRTOS 将系统核心边界与外设驱动清晰分为两层，不在两者间静默降级：

1. **内核与系统边界（永远由 SSRTOS 持有，绝不交由 HAL/LL）**：
   `Reset_Handler`、向量表、异常栈、`SysTick`、`PendSV`、`SVC`、调度、IPC、MPU、Protected 硬件预算比较定时器及后链校验（`ss verify`）始终归属 SSRTOS。启用 HAL 时，由 SSRTOS 生成的 `ss_hal_time.c` 提供 `SystemCoreClock`、`HAL_GetTick`、`HAL_Delay` 与只读 `HAL_RCC_Get{SysClock,HCLK,PCLK1,PCLK2}Freq` 桥接；纯 LL（`api = "LL"`）同样由 `ss_hal_time.c` 导出 `SystemCoreClock`；`check_symbols`（编译期）与 `ss-verify`（链接后 ELF）双重拦截 `HAL_Init`、`SystemClock_Config`、`SystemCoreClockUpdate`、`HAL_MspInit`、`HAL_RCC_*`、`LL_RCC_*`、`HAL_NVIC_*`、`HAL_SYSTICK_*`、`g_pfnVectors` 等越权符号。
   *生命周期与休眠边界*：厂商 HAL/LL 所有者禁止配置 `kernel.recovery`、非 `resume` 的恢复策略（`stop_app`/`restart_app`/`restart_job`）、`shell_control` 或被其他应用 `supervises`，避免直接编程硬件寄存器在应用重启时失控残留；`sleep_clocks` 同时保留显式 `vendor.backends` 与旧版直连 `vendor.devices` 的 APB 休眠门控。未提供 `HAL_RCCEx_Get*Freq` 外设扩展时钟查询（例如 H7 `HAL_UART_Init` 引用 `HAL_RCCEx_GetD3PCLK1Freq`/`GetPLL2/3ClockFreq` 时建议改用 LL 或由集成方审阅）。
2. **驱动选择决策矩阵**：
   - **原生 Rust 驱动（Tier A 已审阅系列，优先默认）**：运行于内核受控边界，支持有界轮询、中断、DMA、EXTI、故障恢复、按应用粒度授权；**Protected 模式强制仅允许原生 Rust**。
   - **受管 HAL/LL 统一轮询桥（Tier A · flat Standard）**：针对 GPIO、UART/USART/LPUART、SPI、I²C 的单线程轮询场景，由 SSRTOS 完成初始化与引脚配置，应用继续调用统一 `ss_driver_*` / Rust `ss::driver::*` 接口（通过链接 `--wrap` 无感切换），无需改动业务代码。
   - **Standard 厂商直调**适用于符合条件的通用目标和原生适配明确列出的扩展。每个控制器显式选择 HAL 或 LL，一个有 C 编译单元的应用单线程持有这些控制器。使用 `ss vendor` 预览并固化带内容摘要的本地快照。片上声明、封装可用性、板级接线和已实现的驱动功能需分别核对。
   - **混合 Rust + C HAL/LL 模式（推荐在 Tier B 上使用 Rust 开发时采用）**：用 `mixed` 模板将安全业务逻辑、状态机、IPC 与任务调度写在 Rust（`app.rs`），将板级外设封装写在同应用配套的薄 C 单元（`bsp.c`，导出少量 `extern "C"` 函数给 Rust 调用），直接复用本地 ST HAL/LL 头文件与宏而无需引入 `bindgen`/不稳定宏转译。

## 在 SSStudio 中接入通用目标

1. 在新建页输入完整料号（例如 STM32F446RET6），评估后选择此型号创建 Standard 工程。也可以从 IOC 新建。IOC 只保留参考引脚，工程按复位时钟启动，导入不会启用 UART 或写入时钟树。
2. 保存配置，打开硬件页的“工程与驱动”。确认应用有一个线程及一个 C 编译单元。在“物理控制器”中逐个添加 `GPIOA`、`TIM2` 等实例，分别选择 HAL 或 LL。
3. 选择与芯片匹配的本地 STM32Cube 包并预览。CLI 检查设备头中的实例声明，拒绝混用其他系列或密度分组的头文件。更改了目标、控制器或所有者后重新预览。确认后再应用，快照位于 `drivers/stm32/`。移除绑定保留已有文件。
4. 在应用中完成引脚、时钟门控及外设初始化。先执行 `ss build .` 和 `ss verify .`，再按板级条件核对实际运行。直接调用的 HAL/LL 属于受信任应用代码。静态声明和链接检查无法证明所有条件分支、寄存器写入或时限。

命令行也可以在建项前用 `ss assess --mcu STM32F446RET6 --pack <本地包> --json`，再以相同的 `--mcu` 和 `--pack` 参数执行 `ss new demo minimal`。仅补充 CMSIS 资料时用 `--header` 代替 `--pack`。评估不执行厂商工程。目标摘要覆盖生成的链接区域上限和设备信息，用户可单独缩小工程的 `flash_bytes`、`ram_bytes`。旧配置的 `target_identity` 为 `UNKNOWN` 时，请在空目录生成新工程并对照 `hardware.toml`，保留应用改动。

## 选择和撤销

以下 PowerShell 示例要求本机已有 STM32Cube 固件包和 Python。空的 F407 工程可直接启用 TIM6 和 TIM7，两个控制器都不占用引脚。先查看变更，再以相同输入批准。示例定时器不产生外部信号。

```powershell
ss new timer_demo minimal --mcu STM32F407VET6
$selection = @("vendor", "timer_demo", "--owner", "blink", "--select", "TIM6=LL,TIM7=HAL", "--pack", $CubeF4)
$plan = (ss @selection --json | ConvertFrom-Json).data
$plan.changes
$plan.hardware_toml
$plan.system_toml
ss @selection --apply --review $plan.review
```

使用 [timer 测试中的 Blink_Run](../tests/engineering/vendor_timer.py) 作为起点，将 `@SERIES@` 换成 `stm32f4xx`。给应用保留足够的栈空间，测试用 2048 字节。执行 `ss build timer_demo` 和 `ss verify timer_demo`。需要还原时，将预览命令改成 `ss vendor timer_demo --remove --json`，复核后加 `--apply --review <摘要>`。还需恢复应用代码及 Native 设备权限。旧快照保留在工程内，未选中版本不参与验证。

* `--pack` 接收含 Drivers 的固件包根目录，或 Drivers 目录本身。也可同时指定 `--hal`、`--header`、`--core`，分别给出 HAL Inc、CMSIS 设备头文件目录和 CMSIS 内核 Include。只在新增或更换快照时需要外部包。
* `--select` 每次给出完整清单。如 `GPIOA=HAL,GPIOB=LL,console=HAL`。别名 console 须已解析到一个具体 USART。若同一所有者原来持有排他 Native 授权，可加 `--transfer`，逐一检查将移除的授权。共享权限、其他应用的授权和重复物理实例仍会阻止操作。
* 本地 `drivers/stm32/<摘要前缀>/manifest.json` 记录文件内容、来源及许可线索。检测到同目录已有修改时拒绝覆盖。工程转交第三方之前须核对这些文件各自的分发条款。SSRTOS SDK 和公开示例不包含厂商源码包。
* 不想引入任何厂商文件时，保留 Native。旧版手写选择方式见[配置说明](CONFIGURATION.md#选择-stm32cube-hal-或-ll)。

## 能力和限制

| 入口 | 已接入 | 使用约束 |
| --- | --- | --- |
| Native | 见[驱动表](STM32_DRIVERS.md) | IRQ、DMA、预算与恢复需按实例核对。只有满足 Protected 条件才可使用对应能力 |
| Standard 统一接口 | GPIO 读写、USART/UART 单字节非阻塞轮询，可用 HAL 或 LL。已映射 SPI 标量交换可用两者，I²C 寄存器访问可用 HAL，I²C v2 还可用 LL | 控制器须配置 `init=1`、引脚、可支持的格式。系统初始化一次。应用使用原 C 或 Rust 接口，选中函数在链接时路由到应用侧静态适配器 |
| Standard 厂商扩展 | 已登记且 `init=0` 的独占控制器可从应用显式调用所选模块。额外定时器清单见 [vendor.toml](../platform/stm32/vendor.toml) | 扩展定时器由平台打开并复核时钟，应用调用本地 HAL 或 LL 轮询。该路径无引脚、DMA 和 IRQ，不开放 TIM5。注册原生 TIM6/7 等实例时必须先移除同名扩展，对应原生能力见[定时器](STM32_DRIVERS.md#通用和高级定时器)。其他扩展须单独审查初始化和硬件所有权 |
| Protected | 目前只开放符合条件的 Native 路径 | 厂商后端缺少隔离、撤销和预算证据，拒绝引入。不会将项目切回 Standard |

统一接口下，配置生成器为选中设备保留一个应用、一个线程。禁止 IRQ、DMA、自动恢复、EXTI 或 IDLE 混用。桥接层核对线程、上下文和参数。HAL UART 只用句柄、标志宏和数据寄存器访问。SPI 和 I²C 轮询传入 5 ms 超时或使用有次数限制的寄存器轮询。这个参数不能当作完成时间上界。错误后释放软件片选并暂停相应总线入口，复位后重新初始化。需要可撤销异步事务的任务优先用 Native。HAL_GetTick、HAL_Delay、SystemCoreClock 由 SSRTOS 提供，要求周期时基、频率整除 1000。禁止应用重新接管 RCC、SysTick、NVIC、启动和异常入口。直接寄存器访问、回调和头文件内联操作仍由 Standard 集成方审查。

## 标量总线接口

已配置引脚并启用控制器的 Standard 工程可选 `--select SPI1=HAL,SPI2=LL,I2C1=HAL`。原有 Native 排他授权需要显式 `--transfer`。在 `--apply` 前核对引脚、后端、被移除的权限和本地来源。控制器的固定端点约束不会转化成对厂商 C 代码的隔离。查看构建目录 `vendor.json` 中的实际选择、片选与保护间隔。未选中的设备继续走原生调用。

* SPI 主机支持统一的全双工 8 位格式、模式 0…3、配置分频、位序及同格式的 CS、CS1…CS7。片选由软件拉低，`no_cs=1` 时不接管片选。C 用 `ss_driver_spi_transfer`、`ss_driver_spi_transfer_word`，Rust 用 `spi_byte`、`spi_word`。word 表示一次片选下先高字节后低字节。H743 用 HAL 标志及寄存器宏或 LL，等待 EOT、TXC 后留出按内核时钟与 SPI 分频换算的间隔，参考 [ST ES0392](https://www.st.com/resource/en/errata_sheet/es0392-stm32h742xig-and-stm32h743xig-device-limitations-stmicroelectronics.pdf#page=47)。其余已测系列的 HAL 路径直接调用 `HAL_SPI_TransmitReceive`。
* I²C 使用 7 位地址和单字节寄存器与值。C 用 `ss_driver_i2c_read/write`，Rust 用 `read_register`、`write_register`。C0 的 HAL I²C 文件在未启用 DMA 的条件下有未使用局部变量，严格编译失败。受管 C0 入口用 HAL 句柄、标志宏和寄存器操作，保持 DMA 禁用。其余 HAL 用 `HAL_I2C_Mem_Read/Write`。LL 仅支持 v2。两种有界 v2 适配器读操作使用重复起始，接收后才清除 STOP，失去仲裁时禁止发送 STOP。
* 要求不同片选使用不同 SPI 格式、硬件 NSS、非 8 位帧、半双工、10 位 I²C、总线恢复、异步调用、IRQ 或 DMA 时请选择匹配的 Native 能力。直接扩展仍需集成方单独核对厂商构建选项和警告。不能将失败后的软件锁定视为硬件总线已经静止。

## 已执行的检查

[初次跨系列记录](../tests/engineering/vendor-build.json)及[复核记录](../tests/engineering/vendor-bridge-current.json)包含五个真实 ARM 链接，覆盖 F103、F405、F407、G474、H743，含 C、Rust 和 LTO。初次接入时构建曾出现 SS452，原因是生成的桥接单元未纳入依赖复算。补录后通过，改写生成依赖或已选头文件仍会失效。主机替身检查所有者、上下文、串口、片选及错误锁定。[定时器记录](../tests/engineering/vendor-timer.json)补充四个链接和 16 次时钟表变更拒绝。以上没有实板传输证据，不能据此认定厂商全部 API 或回调可用。

[紧凑器件复查](../tests/engineering/vendor-compact.json)将同一 GPIO 与 USART 混合工作流扩至 C031、C071 和 G071。选择对应系列的 HAL Inc、精确设备头和 CMSIS 的 core_cm0plus.h。Armv6-M 的上下文核对只使用 IPSR 和 PRIMASK。仍需目标设备的 RAM、Flash 预算和引脚可用。所有第三方源码只进入使用者的本地快照。

[跨系列总线记录](../tests/engineering/vendor-bus.json)含七份 C 或 Rust 制品、21 个配置拒绝。初次误用 PB6 作为 G474 的 I²C1 SCL，配置报 SS208 后按映射改成 PB8/PB9。H743 默认 HSI64 配合 PLL1Q 32 MHz，SPI 分频 32/64 时换算为 64/128 个内核周期。原测试把两路时钟当作同频，且主机替身曾用同名变量递增了循环终值，已纠正并启用 -Wshadow。运行 `python tests/engineering/vendor_bus_control.py` 核对 SPI 调用次序、片选释放、独立故障锁定及 I²C 的重启、超时、仲裁丢失和 NACK。以上仅为主机控制流和交叉编译结果。

## 导入时判断适用性

`ss assess board.ioc --enable USART2 --json` 在 `standard.starter.backend_review.owners` 下给出默认应用逐控制器的 HAL、LL 试算。Rust、混合和 USB 模板在 `standard.templates` 下单列。已建工程使用 `ss assess my_project --json` 的 `backends.review.owners`，或 `ss vendor my_project --json` 的 `review.owners`。SSStudio 在导入页和移植评估页读取相同结果。切换应用后应重新核对“逐项试算与拒绝原因”。

- `CANDIDATE` 表示在配置副本中只绑定这一项、显式移交该所有者的独占授权后，静态配置可接受。`transfer_grants` 是需移交的授权数量。源文件未变动，本地包状态和实板状态均为 `UNKNOWN`。真实选择还要对整组控制器及本地包执行预览、确认、构建和验证。
- `standard_polling` 走统一的轮询接口。`direct_extension` 要求由应用处理初始化、调用与生命周期。未启用的 IOC 条目并未因此获得厂商功能。
- `BLOCKED` 的 `reason` 给出校验器报告的首个原因。先修正再评估。F407 的 I²C v1 支持 HAL 轮询，LL 统一轮询需要 v2。使用定时窗口的 Protected 保留 Native，禁止按推荐自动切换或降级。
- `unmapped` 取自同一 IOC 导入结果，已归一的厂商别名只算一次。保留的未知 IP 和属性需要单独审查。模板通过仅针对选中范围。实板和整机结论不能从 IOC 推导。

离线回归使用 `python tests/engineering/backend_assess.py`，不依赖接板或厂商固件包。

历史合计 `unmapped` 继续保留。`manual_import` 单列 FATFS、FREERTOS 和 MEMORYMAP，分别提示卷权限、任务迁移和链接布局。其余未解析声明进入 `unresolved_ip`。这两组都不会自动启用。[29 个项目的只读抽样](../tests/engineering/ioc-library-8n.json) 中有 8 个需要复核 FATFS，包含 2 个还需迁移 FreeRTOS，另有 1 个需核对 MEMORYMAP。没有剩余未解析的 IP 名称，仍需复核属性、引脚和板级假设。
