# 从 Native 逐个切换到 STM32Cube HAL 或 LL

先用 `ss assess <工程目录> --json` 查看配置。默认使用原生 Rust 驱动。若要保留厂商调用，先按物理实例选择后端，同一控制器的不同名字共享所有权。程序不自动改后端或降低保护级别。可选项见 `ss vendor --mcu STM32F407VET6 --json` 或 `ss vendor <工程目录> --json`。目录里显示的扩展能力仍需本地固件包、有效配置和链接验证。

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
| Standard 统一接口 | GPIO 读写、USART/UART 单字节非阻塞轮询，可用 HAL 或 LL。F1/F4 的 SPI1 + PA4 标量交换可用两者，I²C1/2 的 8 位寄存器访问可用 HAL | 控制器须配置 `init=1`、引脚、可支持的格式。系统初始化一次。应用使用原 C 或 Rust 接口，选中函数在链接时路由到应用侧静态适配器 |
| Standard 厂商扩展 | 已登记且 `init=0` 的独占控制器可从应用显式调用所选模块。额外定时器清单见 [vendor.toml](../platform/stm32/vendor.toml) | 扩展定时器由平台打开并复核时钟，应用调用本地 HAL 或 LL 轮询。该路径无引脚、DMA 和 IRQ，不开放 TIM5。注册原生 TIM6/7 等实例时必须先移除同名扩展，对应原生能力见[定时器](STM32_DRIVERS.md#通用和高级定时器)。其他扩展须单独审查初始化和硬件所有权 |
| Protected | 目前只开放符合条件的 Native 路径 | 厂商后端缺少隔离、撤销和预算证据，拒绝引入。不会将项目切回 Standard |

统一接口下，配置生成器为选中设备保留一个应用、一个线程。禁止 IRQ、DMA、自动恢复、EXTI 或 IDLE 混用。桥接层核对线程、上下文和参数。HAL UART 只用句柄、标志宏和数据寄存器访问。SPI 和 I²C 轮询传入 5 ms 超时或使用有次数限制的 LL 轮询。这个参数不能当作完成时间上界。错误后释放软件片选并暂停相应总线入口，复位后重新初始化。需要可撤销异步事务的任务优先用 Native。HAL_GetTick、HAL_Delay、SystemCoreClock 由 SSRTOS 提供，要求周期时基、频率整除 1000。禁止应用重新接管 RCC、SysTick、NVIC、启动和异常入口。直接寄存器访问、回调和头文件内联操作仍由 Standard 集成方审查。

## 已执行的检查

[初次跨系列记录](../tests/engineering/vendor-build.json)及[复核记录](../tests/engineering/vendor-bridge-current.json)包含五个真实 ARM 链接，覆盖 F103、F405、F407、G474、H743，含 C、Rust 和 LTO。初次接入时构建曾出现 SS452，原因是生成的桥接单元未纳入依赖复算。补录后通过，改写生成依赖或已选头文件仍会失效。主机替身检查所有者、上下文、串口、片选及错误锁定。[定时器记录](../tests/engineering/vendor-timer.json)补充四个链接和 16 次时钟表变更拒绝。以上没有实板传输证据，不能据此认定厂商全部 API 或回调可用。

[紧凑器件复查](../tests/engineering/vendor-compact.json)将同一 GPIO 与 USART 混合工作流扩至 C031、C071 和 G071。选择对应系列的 HAL Inc、精确设备头和 CMSIS 的 core_cm0plus.h。Armv6-M 的上下文核对只使用 IPSR 和 PRIMASK。仍需目标设备的 RAM、Flash 预算和引脚可用。所有第三方源码只进入使用者的本地快照。
