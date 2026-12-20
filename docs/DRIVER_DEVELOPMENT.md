# 设备与外部驱动

实际端点、方向、共享与独占规则见[设备授权表](DEVICE_PERMISSIONS.md)。用户驱动的源码、初始化与授权需求见[驱动包](DRIVER_PACKAGES.md)。

芯片无关的权限和并发管理在 driver，F407 IP 事务在 platform/stm32，MMIO 和 DMA 缓冲区隔离在 arch/arm/driver.rs。配置器读取 [映射子集](../platform/database/stm32f407vg.toml)。只有 settings.init = 1 才配置对应时钟及引脚。复位 HSI 16 MHz，APB1/2 不分频。设备未初始化时不会主动启用。禁止复用 SWD 引脚。板级接线、上拉、复用、电平及供电必须按实际板确认。

|实例|当前能力|约束|
|---|---|---|
|GPIOA–E|输入和 BSRR 原子置复位|显式声明的输入或推挽输出|
|USART2|8N1 收发，支持中断连续接收及 TX DMA|PA2/PA3，DMA1 Stream6 Channel4，单次最多 64 字节|
|SPI1|模式 0..3，Standard 同步 8/16 位或单次片选 1..64 字节分步事务|PA4 低有效片选，1 MHz|
|I2C1、I2C2|100 kHz，7 位地址，每方向 0..64 字节组合事务。Standard 同步单字节独占单主机总线可选 `bus_clear=1`|分别为 PB6/7 和 PB10/11，需外部上拉|
|CAN1|标准数据帧，4 字节，500 kbit/s|默认静默回环，非 FD。接收只取 FIFO0 头部匹配的 ID|
|TIM2|1 MHz 计数，CH1 PWM|period_us 为重装周期。外部输出需声明 PA0，[内部比较模式](TIMER_CONTROL.md) 禁止配置输出引脚|
|ADC1 / DAC|单次 12 位 ADC、DAC 通道 1|模拟引脚按数据库约束|
|FLASH|对齐的 32 位地址范围读取|仅 Standard 非 MPU，无擦写接口|
|SDIO|400 kHz 有限识别命令，或 200 kHz [只读单块](SD_READ.md)|复位时 PLL 未占用。需外接卡座和上拉，实卡未测|

外设访问由已生成的 SS_DEVICE_ 常量和 Rust HANDLE_ 句柄标识。first 与 last 为含端点范围。串口和计时器使用 0，SPI 为片选号，GPIO 为端口内引脚号，I2C 为裸 7 位地址，CAN 为标准 ID，ADC、PWM 和 DAC 为通道号。Flash 必须覆盖整个读取长度。管理、配置和复位权限需要独占。同一设备的非阻塞调用在单核异常临界区内串行化。读写和配置权分开，普通应用没有直接重设外设的 API。

分步 SPI、I²C 和中断接收的 C/Rust 接口、适用芯片、时间影响、复位与隔离规则见[事务契约](STEPPED_IO.md)。ADC 分步采样和其余控制器等待条件见[同步等待审查](DRIVER_TIMING.md)。

## 外部器件

[示例](../examples/driver) 仅调用标准 SPI API。参考 [MAX6675 数据手册](https://www.analog.com/media/en/technical-documentation/data-sheets/max6675.pdf)，片选保持低电平读 16 个时钟，检查断偶与保留位，返回以 0.25 °C 为单位的整数，间隔 250 ms。示例配置 PA4/5/6/7 为 CS/SCK/MISO/MOSI，传感器无需 MOSI。该接线只用于说明。已测试主机模拟帧；没有传感器和逻辑分析仪的实测。普通驱动可列在 apps.sources，独立线程或独立应用使用相同权限规则。

参考 [ST RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f4xx-reference-manual-stmicroelectronics.pdf) 及 [CMSIS Device F4 v2.6.10](https://github.com/STMicroelectronics/cmsis-device-f4/blob/v2.6.10/Include/stm32f407xx.h) 核对寄存器。未链接厂商 HAL 或 RTOS。USB、Ethernet、外部存储器的通用读写和 SD 卡写入尚未适配。

### H743 Standard QUADSPI 识别

在硬件配置中选择 [QUADSPI 的六根 Bank 1 引脚](../tests/hardware/stand/qspi.hw.toml)，只分配 read。应用通过 `ss_driver_qspi_identify(id, index, &word)` 或 Rust `Device::qspi_identify` 读取。索引 0 为 JEDEC ID，厂家代码位于 23..16。1 至 64 对应 SFDP 参数表的前 64 个小端字。独立检查器核对 AF、权限和 SVC 120，内核运行时核对应用栈输出。没有任意指令接口或用户区读写。测试边界见[实板说明](../tests/hardware/README.md)。

### 内部参考和 ADC 权限

[F103](F103.md) 和 F407 ADC1 通道 17、G474 ADC1 通道 18、H743 ADC3 通道 19 支持 `settings.vrefint=1`。仅声明选中的通道并分配 read。外部引脚与内部通道可分别授权，区间不可穿过未配置通道。详见[采样程序、计时与复核](ANALOG.md)。

### 移交可复用驱动

普通项目不需要驱动清单。传递给其他工程时，可把使用条件、支持的 MCU、编译单元、版本、依赖、初始化函数和设备要求随源码放入可选的 [driver.toml](../examples/driver/driver.toml)。使用方法与限制见[驱动包注册](DRIVER_PACKAGES.md)。
