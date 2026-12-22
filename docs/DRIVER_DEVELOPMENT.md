# 设备与外部驱动

## 选择目标和接口

先查[芯片配置](../tools/config/src/chip.rs)和下表，再核对具体封装、板级引脚、复用和电气条件。表中列的是仓库已描述的实例，不代表芯片的全部能力。GPIO 按各封装允许的端口和位检查。名称中带料号的数据库可供多个匹配料号使用，容量仍按所选型号计算。

|芯片配置|平台表中的实例|运行模式和限制|
|---|---|---|
|[F103C8](../platform/database/stm32f103c8.toml)|USART1/2、SPI1、I2C1/2、TIM2、ADC1、FLASH|Standard，当前端口无应用 MPU 和 UART TX DMA。见 [F103 范围](F103.md)|
|[F407VE、VG、ZE](../platform/database/stm32f407vg.toml)|USART1/2、SPI1、I2C1/2、CAN1、TIM2、ADC1、DAC、FLASH、SDIO|两种模式。SDIO 的原始命令与直接读限 Standard，Protected 通过[具名存储](STORAGE.md)访问|
|[G474RC、RE](../platform/database/stm32g474re.toml)|USART2、TIM1、ADC1、FDCAN1、FLASH|Standard 和 Protected。数据库未提供 SPI、I²C 或 USART1 的接线|
|[H743ZI](../platform/database/stm32h743zi.toml)|USART1/2、TIM1、ADC3、FDCAN1、FLASH、SDMMC1、QUADSPI|两种模式。ADC3 仅内部参考。Protected 的 SDMMC1 和 QUADSPI 由[存储所有者](STORAGE.md)独占|

各型号的原始 FLASH 读取限平坦 Standard。树中的 USB、外部存储器等平台辅助代码不会自动提供可在 `hardware.toml` 注册的实例。缺少配置器、权限检查、运行时和复核支持的接口不作为可调用的官方驱动。

1. 在 `hardware.toml` 为实际使用的实例指定 `settings.init = 1`，按数据库配置引脚和必要的 IRQ、DMA 路由。保留 SWD 引脚。`[external]` 的器件说明不授予应用权限。
2. 在 `system.toml` 的所属应用内设置 `permissions`。按[设备授权表](DEVICE_PERMISSIONS.md)逐条核对端点、方向、独占和共享。`ss validate` 检查组合，`ss build` 生成制品，`ss verify` 复核设备表、授权和链接结果。
3. [驱动管理](../driver/src)处理授权和事务，[STM32 平台](../platform/stm32/src)实现寄存器操作，[ARM 入口](../arch/arm/driver.rs)从活动线程取得身份并检查用户缓冲。平台特性按已启用的设备族和访问方式[选择与复核](../tools/cli/src/gen/selection.rs)。`SS447` 表示平台编译记录与应选配置不符。删除应用调用而仍保留 `init = 1` 时，平台可能仍会启用设备。
4. 外部器件的协议逻辑在普通应用中实现，可[注册为驱动包](DRIVER_PACKAGES.md)。需要限制对业务数据和设备的访问时，分配独立的非特权应用和端口。把社区代码链接进异常、启动或平台实现会扩大可信计算基，须重新评估整个受影响路径。

## F407 参考引脚和工作方式

以下按 HSI 16 MHz、APB1/2 不分频的参考工程说明。具体项目只能选择彼此兼容的引脚组合，例如 PA2 不能同时作 USART2_TX 和 ADC1_IN2。

|实例|当前能力|约束|
|---|---|---|
|GPIOA–E|输入和 BSRR 原子置复位|显式声明的输入或推挽输出|
|USART1、USART2|8N1 收发，均支持中断连续接收|PA9/10 或 PA2/3。仅 USART2 具备 TX DMA，DMA1 Stream6 Channel4，单次最多 64 字节|
|SPI1|模式 0..3，Standard 同步 8/16 位或单次片选 1..64 字节分步事务|PA4 低有效片选，1 MHz|
|I2C1、I2C2|100 kHz，7 位地址，分步事务每方向 0 到 64 字节，收发长度不可同时为零。Standard 同步单字节独占单主机总线可选 `bus_clear = 1`|分别为 PB6/7 和 PB10/11，需外部上拉|
|CAN1|标准数据帧，4 字节，500 kbit/s，APB1 只接受 16 或 24 MHz|默认静默回环，非 FD。接收只取 FIFO0 头部匹配的 ID|
|TIM2|1 MHz 计数，CH1 PWM|period_us 为重装周期。外部输出需声明 PA0，[内部比较模式](TIMER_CONTROL.md) 禁止配置输出引脚|
|ADC1 / DAC|单次 12 位 ADC、DAC 通道 1|模拟引脚按数据库约束|
|FLASH|对齐的 32 位地址范围读取|仅 Standard 非 MPU，无擦写接口|
|SDIO|Standard 可用 400 kHz 识别命令，或 200 kHz [只读单块](SD_READ.md)。具名存储走独立分频|复位时 PLL 未占用。单数据线，已在 F407VE [实卡测试](../tests/alpha/FIELD30.md)|

外设访问由生成的 C 常量 `SS_DEVICE_…` 和 Rust 句柄 `HANDLE_…` 标识。`first` 与 `last` 定义闭区间。串口和计时器计数读取使用 0，SPI 为片选号，GPIO 为端口内引脚号，I²C 为未左移的七位地址，CAN 为标准 ID，ADC、PWM 和 DAC 为通道号。Flash 授权必须覆盖整个读取长度。设备管理、配置和复位权限需要独占，和读写权分别检查。获授权的无引脚内部比较定时器可用 `ss_driver_timer_reset(id)` 复位其计数和比较状态，不提供任意外设复位或寄存器写入。

## 模式、时间和错误处理

- Protected 对启用的 SPI、I²C 和 ADC 自动采用分步处理，拒绝 `stepped = 0`。Standard 显式选择 `stepped = 1` 可复用这条路径。分步模式要求周期节拍和权限检查，I²C 不可同时使用 `bus_clear = 1`。旧 SPI/I²C 同步包应先移植。ADC 使用原读取 API 处理 `SS_WOULD_BLOCK` 和重试。
- [分步 SPI、I²C 和 UART](STEPPED_IO.md)规定了提交、轮询、撤销和接收条件。`rx_irq = 1` 要求显式 IRQ、独占读权限及设备权限检查，全工程限一个接收实例。UART TX DMA 另需匹配的 USART2 DMA 路由、`write` 与 `dma` 权限及可达内存。DMA 完成表示已读出发送缓冲，最终串行位和对端响应仍需另查。
- 分步总线每控制器只容纳一笔在途事务。保留原线程、设备、代次，按返回值重试或撤销。撤销无法收回已经发出的字节。控制器释放无法确认时按隔离故障处理。见[软件所有权与重建](DMA_MODEL.md)及[官方驱动等待路径](DRIVER_TIMING.md)。寄存器访问次数上限无法直接换算为时间上界。
- Protected 保留 TIM5 和外部 IRQ 50 给[硬件预算比较](TIME_PROTECTION.md)，应用不可复用。Protected 的 SDIO、SDMMC1 与 QUADSPI 必须通过[具名分步存储](STORAGE.md)使用。缺少所有者、仍选择原始命令或识别配置时拒绝。
- 分步总线、分步 ADC、中断接收、SD 单块读取以及不能模拟相应外设的 CPU 代理会使 `ss test` 返回 `SS512`。普通镜像仍应在匹配的工具链上构建和复核。实际引脚传输、外部中断、线速和断电恢复需在目标环境单独测量。

[Standard 三板记录](../tests/acceptance/checkpoints/D7.json)及 [Protected 三板记录](../tests/acceptance/checkpoints/D8.json)来自 `80653ae` 的内部时钟、无外部引脚试验。测试到的 DMA、ADC、内部定时器或事务清理行为只适用于各自列明的配置。

## 外部器件

[外部实板记录](../tests/alpha/FIELD30.md)包括两块 F407 的 CAN1 和另一对板间 UART。CAN 发送成功表示进入发送邮箱。接口不报告远端已收到，不能据此释放端到端确认状态。需要可靠交付时应在应用协议中校验序号和应答，并处理超时、拥塞和重复。UART 的 USART3 仅用作独立测试对端，未增加通用驱动。

[MAX6675 示例](../examples/driver) 采用 Standard 的同步 SPI1 接口。参考 [MAX6675 数据手册](https://www.analog.com/media/en/technical-documentation/data-sheets/max6675.pdf)，片选保持低电平读 16 个时钟，检查断偶与保留位，返回以 0.25 °C 为单位的整数，间隔 250 ms。示例配置 PA4/5/6/7 为 CS/SCK/MISO/MOSI，传感器无需 MOSI。分步组合事务可参考 [TMP102 示例](../community/tmp102/README.md)，仅用 I²C1 地址 `0x48`。两个示例均有主机协议测试，未据此验证传感器或线路。

F407 参考 [ST RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f4xx-reference-manual-stmicroelectronics.pdf) 及 [CMSIS Device F4 v2.6.10](https://github.com/STMicroelectronics/cmsis-device-f4/blob/v2.6.10/Include/stm32f407xx.h) 核对寄存器。未链接厂商 HAL 或 RTOS。上述应用接口不提供通用 USB、Ethernet、外部存储器任意读写或 SD 卡写入。

### H743 Standard QUADSPI 识别

在硬件配置中选择 [QUADSPI 的六根 Bank 1 引脚](../tests/hardware/stand/qspi.hw.toml)，只分配 read。应用通过 `ss_driver_qspi_identify(id, index, &word)` 或 Rust `Device::qspi_identify` 读取。索引 0 为 JEDEC ID，厂家代码位于 23..16。1 至 64 对应 SFDP 参数表的前 64 个小端字。独立检查器核对 AF、权限和 SVC 120，内核运行时核对应用栈输出。没有任意指令接口或用户区读写。测试边界见[实板说明](../tests/hardware/README.md)。

### 内部参考和 ADC 权限

[F103](F103.md) 和 F407 ADC1 通道 17、G474 ADC1 通道 18、H743 ADC3 通道 19 支持 `settings.vrefint=1`。仅声明选中的通道并分配 read。外部引脚与内部通道可分别授权，区间不可穿过未配置通道。详见[采样程序、计时与复核](ANALOG.md)。

### 移交可复用驱动

普通项目不需要驱动清单。传递给其他工程时，可把使用条件、支持的 MCU、编译单元、版本、依赖、初始化函数和设备要求随源码放入可选的 [driver.toml](../examples/driver/driver.toml)。使用方法与限制见[驱动包注册](DRIVER_PACKAGES.md)。
