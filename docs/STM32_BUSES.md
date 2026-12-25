# 原生 SPI、I²C 和 UART

每个启用的控制器有自己的事务、缓冲区、代次和截止时间。驱动不保留应用指针。已有 F1/F4 的单字节或单字接口保持原配置。Protected、扩展实例、扩展格式和显式 `stepped=1` 使用分步 API，要求开启设备权限和周期节拍。应用不轮询时，超时仍由内核节拍处理。分步服务不提供连续 SCK 或字节间最大间隔保证。

## 选择传输方式

| 需求 | 接口 | 缓冲及边界 |
|---|---|---|
|少量寄存器访问、传感器指令|原有 `spi_start`、`i2c_start`、`uart_dma_start` 或 `uart_irq_start`|保持既有短包 ABI，最多 64 B，UART 事件模式和 I²C 从机收发合计 64 B|
|较长的独立事务、保持片选、I²C 组合访问、不定长串口包|新增长帧接口 `bus_frame_*`|每个有效方向可选 65..4096 B 容量，每次在栈上交接最多 64 B|
|连续的串口字节流|接收中断或循环 DMA 与 `uart_read_try`|需要及时消费，循环接收有独立缓冲，不能同时收长帧|

## 示例

G474RE 和 H743ZI 都可选择下面的组合。确认实际布线、片选极性和上拉电阻后再启用。示例展示配置，不指定外部器件。

```toml
[pins]
PB0 = "SPI2_CS"
PB13 = "SPI2_SCK"
PB14 = "SPI2_MISO"
PB15 = "SPI2_MOSI"
PB8 = "I2C1_SCL"
PB9 = "I2C1_SDA"

[[devices]]
name = "SPI2"
pins = ["PB0","PB13","PB14","PB15"]
settings = { init=1, mode=3, divider=16, data_bits=16, hw_cs=0 }

[[devices]]
name = "I2C1"
pins = ["PB8","PB9"]
settings = { init=1, speed_hz=100000, rise_ns=800, fall_ns=200 }
```

应用的 `permissions` 可写成

```toml
permissions = [
  {device="SPI2",rights=["read","write"],exclusive=true},
  {device="I2C1",rights=["read","write"],first=82,last=82,exclusive=true}
]
```

使用 [C 头文件](../sdk/c/include/ss_driver.h)中的 `ss_driver_spi_start` 或 `ss_driver_i2c_start`。将 `SsBusRequest` 和输出 `SsDriverPacket` 放在发起线程栈上。提交成功后保留返回的 generation。同一线程用 `ss_driver_bus_poll_try` 取结果，遇到 `SS_WOULD_BLOCK` 让出执行时间后再试。需要中止时用 `ss_driver_bus_cancel`。超时为 1 到 tick_hz 个节拍。Rust 使用设备上的 `spi_start`、`spi_exchange_start`、`i2c_start`、`bus_poll_try` 和 `bus_cancel`。超时或撤销无法逆转从设备已经接受的字节。控制器无法确认停止时保留隔离。

## 一次事务传输超过 64 字节

在 SSStudio 选择已启用的原生控制器，在“实例参数”填入长帧容量。也可在上面的 `settings` 增加 `frame_bytes=512`。SPI 和 I²C 可以用分步访问、中断或已支持的 DMA，UART 需要 `event_irq=1` 或显式的 DMA 方向。若 RX 选择了循环 DMA，仅 TX 可用于长帧。短包和长帧共用同一控制器、同一权限和忙状态。仅用短包时删除该参数即可裁剪长帧系统调用、表和额外缓冲。

[完整 C 示例](../examples/uart_frames/receiver.c)在 F407 上为 USART2 RX 预留 512 字节。编译用 `ss new rx uart_frames`、`ss build rx`、`ss verify rx`。如下把事务步骤应用到其他外设。

1. 在当前线程栈上准备 `SsBusFrameRequest`，设置总发送和接收**字节**数。调用 `ss_driver_bus_frame_start(id, endpoint, &request, timeout)`，成功后保留 `request.generation`。Rust 用 `handle.bus_frame_start(endpoint, tx_bytes, rx_bytes, timeout)`。端点沿用 SPI 片选或 I²C 未移位地址，UART 用 0。纯接收立即启动。
2. 有发送数据时，按 0 开始的连续字节偏移填写 `SsBusFrameWrite`，依次调用 `ss_driver_bus_frame_write(id, generation, &part)` 或 Rust `bus_frame_write(generation, offset, bytes)`，每次 1..64 B。上传最后一段后自动启动。SPI 全双工收发等长，单线仅选一个方向。多字节数据沿用原位宽和掩码规则，长度须为整字倍数。授权和 DMA 方向不随分段改变。
3. 循环调用 `ss_driver_bus_frame_read_try(id, generation, &reply)` 或 `bus_frame_read_try(generation)`。收到 WOULD_BLOCK 时按总线速率、调度预算和超时选择下一次轮询时机。成功时检查实际总长、偏移和数据长度，消费 `reply.data[0..length]` 或 Rust 的 `bytes()`。到 `offset + length == total` 或 `is_last()` 结束。只发也要取一次长度为零的完成记录。UART IDLE 可提前给出非空前缀。
4. 同一线程持有事务直至完成、取消或故障。需要放弃时用 `ss_driver_bus_cancel` 或 `bus_cancel`。超时从申请开始计入上传、硬件和取回，不能靠分段续期。错误可能发生在外部器件已收到部分数据之后，重新提交前由应用判断是否可重复执行。无法确认设备停稳时隔离。

每个方向的额外空间为 `ceil(frame_bytes / 32) × 32` B，另有少量控制状态。H743 上 BDMA 缓冲在 SRAM4 既有短包区之后，其余 DMA 使用 AXI SRAM。查看 `.ss/build/image.json` 的 `frame_layout`、`frame_staging` 和 `bdma_staging`。I²C v2 用 TCR/RELOAD 续接 255 字节段，内部换段不发布中间结果。SPI 不因上传或取回分段重新选择外设。这里不保证连续时钟、无间隙串口捕获或设备持续响应。

[交叉构建检查](../tests/engineering/frames_build.py)和[结果](../tests/engineering/frames-build.json)覆盖短包裁剪、F103、F407、G474、H743，包含 DMA、BDMA、事件、分步模式与受保护镜像。实物吞吐率和总线时序待复测。

### SPI 主机

| 系列 | 代表封装实例 | 数据位 | 单线 |
|---|---|---|---|
| F103C8 | SPI1..2 | 8、16 | 发送 |
| F407VE | SPI1..3 | 8、16 | 发送 |
| F401 | SPI1..3，V 封装还支持 SPI4 | 8、16 | 发送 |
| F411 | SPI1..5 | 8、16 | 发送 |
| G474RE | SPI1..3 | 4..16 | 发送 |
| G474M / V / Q | SPI1..4 | 4..16 | 发送 |
| H743ZI | SPI1..3 和 SPI4..6 | 前三路 4..32，后三路 4..16 | 按事务发送或接收 |

* `mode` 为 0..3 的 CPOL/CPHA 组合，`divider` 为 2..256 的二次幂，默认 16。`lsb_first=1` 选择低位先出。软件片选为低有效推挽输出，允许其他空闲 GPIO，硬件片选使用 `hw_cs=1` 并核对 NSS 复用脚。硬件 NSS 仅端点 0。软件片选最多 8 路，见下例。
* 全双工收发等长。4..8、9..16、17..32 位帧分别用 1、2、4 字节小端存放，未用高位清零，普通请求至多 64 字节。`half_duplex=1` 去掉 MISO，使用一条数据线，每次仅指定一个非零长度。F1/F4/G4/C0/G0 当前均不开放单线主机接收，避免时钟失控。H7 启用 TSIZE，传输完成后保留一个 SCK 周期的分步延时并禁用 SPI，依据 [ES0392](https://www.st.com/resource/en/errata_sheet/dm00368411-stm32h742xig-and-stm32h743xig-device-limitations-stmicroelectronics.pdf) 规避过快重启和末位截短。单线接收仍需应用足够快地取数，溢出返回错误。
* 第一次使用要核对时钟树、数据手册频率及电路限制。从机见下节。未适配 TI 帧、硬件 CRC。
* [G474 SPI4](https://www.st.com/resource/en/datasheet/stm32g474ce.pdf#page=62) 在 M、V、Q 封装可用 PE11..14 的 NSS/SCK/MISO/MOSI，DMA 请求为 RX 106、TX 107，IRQ 84。C、R 仍不列出此控制器。[H743 SPI6](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=2159) 可选 PA4..7 AF8，或 PA15 AF7 与 PB3..5 AF8，IRQ 86，按 PCLK4 或显式内核时钟计算。支持分步、事件中断和 [BDMA](#h743-的-bdma)。不得借用其他控制器的 DMA1/2 请求。[跨封装示例](../tests/engineering/spi_extra.py) 与 [ARM 复核](../tests/engineering/spi-extra.json)限离线。

### SPI 帧格式与片选时序

默认采用 Motorola 帧。以下选项在主机上叠加到常规设置。控制字由主机构建工具计算，固件沿用原先的初始化、读回、逐步收发、中断和静态 DMA。实物边界见[工程记录](../tests/engineering/spi-framing.json)。

|配置|适用范围|行为|
|---|---|---|
|`ti_mode=1, hw_cs=1, mode=0`|F4、G4、H7、C0、G0|使用 TI 同步脉冲和硬件时钟相位，使用全双工和 MSB 优先。当前从机需普通低有效 NSS|
|`nss_pulse=1, hw_cs=1`|G4、C0、G0|在 Motorola 模式 0 或 2 的帧间插入片选脉冲|
|`nss_pulse=1, hw_cs=1, data_idle=3, ss_idle=2`|H7|帧间空闲 MIDI 和片选建立 MSSI 取值各为 0 至 15 个 SCK 周期。产生脉冲时 MIDI 至少为 2。未启用脉冲时仍可单独设置间隔|
|`nss_high=1, hw_cs=1`|H7|硬件主机 NSS 高有效。软件选通仍低有效|
|`io_swap=1`|H7 全双工|交换 MOSI 与 MISO 的数据方向。引脚仍按芯片原复用名称选择|
|`keep_io=0`|H7 主机|取消空闲时强制保留复用输出，板上须保证外部器件不会误选中。默认保持原先的 AFCNTR=1|

CubeMX 对应 TIMode、NSSPMode、NSSPolarity、MasterSSIdleness、MasterInterDataIdleness、IOSwap 及 MasterKeepIOState。存在软件片选、从机、TI 或不满足时序等条件时，导入器对未生效的普通 NSS 脉冲给出提示。开启硬件 CRC 的实例须另行适配。参考 [RM0440](https://www.st.com/resource/en/reference_manual/dm00355726-stm32g4-series-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=1851) 和 [RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=2183)。硬件提供的帧间隔下限不能约束应用或中断引入的额外空隙。接入实际主从设备时复核帧边界、极性、间隔及取消后的重新同步。

### 同一 SPI 接多个器件

```toml
[pins]
PA5 = "SPI1_SCK"
PA6 = "SPI1_MISO"
PA7 = "SPI1_MOSI"
PB0 = "SPI1_CS"
PA4 = "SPI1_CS1"

[[devices]]
name = "SPI1"
pins = ["PA4","PA5","PA6","PA7","PB0"]
settings = { init=1, mode=0, divider=16, data_bits=8, cs1_mode=3, cs1_divider=64, cs1_data_bits=16 }
```

将 `{device="SPI1",rights=["read","write"],first=0,last=1,exclusive=true}` 加入所有者的授权。SSStudio 在实例参数内可将空闲 GPIO 分给各片选。端点按 `_CS`、`_CS1` 至 `_CS7` 连续编号，顺序与 pins 数组无关。第二路可用 C 的 `ss_driver_spi_start(SS_DEVICE_SPI1,1,&req,20)` 或 Rust 的 `d.spi_start(1,&[0x34,0x12],20)`。例中第二路采用 16 位帧，传输长度要为偶数。

- 选项 `csN_mode`、`csN_divider`、`csN_data_bits` 和 `csN_lsb_first` 可分别覆盖主参数，未填时继承主参数。数据线、半双工选择、IRQ 和 DMA 模式由整个总线共用。需要 DMA 时给同一应用增加 dma 权限。
- 硬件 NSS、内部寄存器台架及兼容同步调用不扩展端点。不会把 IOC 的普通 GPIO 自动认作某个从设备。请核对独立的片选绑定及授权，按实际芯片和器件规定选择速率。应用不得另行驱动这些片选。
- 控制器一次只容纳一个请求。有额外片选时，每次在启动前检查全部片选输出锁存器均为高，再重新配置本实例。选中后在启动数据传输前复读锁存器。取消、超时与所有者退出用已选路由撤销。固件只能检查寄存器，不能证明外部设备实际释放了 MISO。未提供跨请求保持片选、改变电平极性或同一从机的多个 NSS 输入。
- [C / Rust 样例](../tests/engineering/multics_build.py)和[离线检查](../tests/engineering/multics-build.json)分别覆盖分步、中断及 DMA 适配。回读失败、占用、换路与撤销另有[寄存器模型测试](../platform/stm32/src/bus/tests.rs)。

### SPI 从机（Experimental）

固定长度、全双工、外部时钟和低有效硬件 NSS，一次选中对应一次请求。与 SPI 主机共用帧宽、模式、位序、分步推进、中断、静态 DMA、缓存和票据接口，按实例选择。当前仅走 Native，Standard 和 Protected 都要求周期节拍与设备权限。没有器件协议、持续监听和帧长自发现。

```toml
# hardware.toml，F407 的 SPI2
[pins]
PB12 = "SPI2_CS"
PB13 = "SPI2_SCK"
PB14 = "SPI2_MISO"
PB15 = "SPI2_MOSI"

[[devices]]
name = "SPI2"
pins = ["PB12","PB13","PB14","PB15"]
irq = 36
settings = { init=1, slave=1, hw_cs=1, mode=0, data_bits=8, event_irq=1 }
```

- 在 system.toml 给所有者授权端点 0 的独占读写。轮询时去掉 irq 和 event_irq。DMA 用 `dma_tx=1,dma_rx=1` 替换中断选项，另授 dma 权限。省略 divider，外部主机控制时钟。CubeMX 需要 `SPI_MODE_SLAVE`、`SPI_NSS_HARD_INPUT` 和真实 NSS 复用脚。只影响指定外设。不要把 NSS 当成 GPIO 输出。
- 先准备响应。C 用 `ss_driver_spi_start`，Rust 用 `port.spi_start(0, &bytes, timeout)`，收发长度相等并按帧宽对齐。提交成功后通过应用协议通知主机可以拉低 NSS。DMA 提交还检查发送计数已经推进。每次启动必须重新预装，主机不可背靠背选中。参考 [ST AN5543](https://www.st.com/resource/en/application_note/an5543-enhanced-methods-to-handle-spi-communication-on-stm32-devices-stmicroelectronics.pdf)。
- 轮询或中断时主机须留足换字间隔。仍须调用总线轮询接口收尾。驱动检查接收计数、NSS 高电平以及 H7 的 EOT。DMA 还需收发两侧完成。F4、G4 的从机 BSY 可能不复位，见 [F407 勘误](https://www.st.com/resource/en/errata_sheet/es0182-stm32f405407xx-and-stm32f415417xx-device-errata-stmicroelectronics.pdf#page=29)和 [G474 勘误](https://www.st.com/resource/en/errata_sheet/dm00500968-stm32g471xx473xx474xx483xx484xx-device-errata-stmicroelectronics.pdf#page=29)。
- 可观测的溢出、短选中和多余接收会报错。外部主机停止时，未完成的请求可能只能通过超时结束。取消会复位本实例。DMA 无法停止时保留绑定。NSS 仍低时拒绝重新启动。软件采样无法发现每个短脉冲，旧 IP 不能可靠检测所有 TX 欠载。不能据此推断对端收到了预期字节。高吞吐量优先用 DMA，按应用要求加序号和校验。
- [主机切点](../platform/stm32/src/bus/tests/target.rs) · [DMA](../platform/stm32/src/bus/burst/tests/target.rs) · [离线工程](../tests/engineering/spi_target.py) · [10 份 ARM 制品检查](../tests/engineering/spi-target.json)。待实测首位、双向内容、最大可用外部时钟、连续片选间隔和异常重新同步。未经验证不要把从机直接接入多从机共享 MISO 的总线。

### I²C 主机

* F103C8 支持 I2C1..2，F407VE 支持 I2C1..3，G474RE 和 H743ZI 支持 I2C1..4。默认按未移位的七位地址 0x08..0x77 授权。普通请求每个方向 0..64 字节，至少一个方向非空。写后读在同一事务中发重复 START。
* 显式设置 `address_bits=10` 选择十位总线，使用原始地址 0..1023。一个控制器一次配置一种位数，所有授权和请求都按该位数解释。即使目标地址小于 128 仍发送十位地址帧。更改配置后重新核对每条授权。C 用原 `ss_driver_i2c_start`，Rust 用 `d.i2c_start_at(0x355,&[0x11],2,10)`。旧 `i2c_start` 的地址参数仍是 u8。旧同步 API 仅适用七位。IOC 的 `I2C_ADDRESSINGMODE_10BIT` 导入同一设置，`--endpoints I2C1=0x355` 只授权该设备。
* [F1/F4 协议](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=759) 先发写地址头和低八位，读时重复起始后只发含读位的头。[G4/H7 协议](https://www.st.com/resource/en/reference_manual/dm00355726.pdf#page=1679) 对纯读设置完整十位序列，写后读才设 HEAD10R。主机模型验证两类序列、DMA 切向和 NACK。见 [C / Rust 与 IOC 样例](../tests/engineering/i2c_ten_build.py)和[离线记录](../tests/engineering/i2c-ten-build.json)。未做十位从设备实测。
* `speed_hz` 是标称上限，默认 100000。F1/F4 支持 10–400 kHz，工具计算 CCR 和 TRISE。C031/C071/G071/G474/H743 的 I²C v2 支持从 10 kHz 到 1 MHz 的目标，取决于时钟和线路。普通模式和快速模式默认用模拟滤波器 50–260 ns。分频向慢侧取整，边沿、同步、滤波和时钟拉伸会进一步降低速率。导入 IOC 识别 `I2C_Fast_Plus`，按当前时钟重算 TIMINGR。
* 超过 400 kHz 时选择 Native。工具要求 `rise_ns`、`fall_ns` 均不超过 120，默认均为 120。只开启该控制器的 SYSCFG FMP 位，默认在 PE 清零时关闭模拟滤波，配置超过 50 ns 的数字滤波深度。静态求解约束低电平至少 500 ns、高电平至少 260 ns、数据建立至少 50 ns，数据有效时间最多 450 ns。计算分别使用时钟周期向下和向上取整值，覆盖输入的转换区间和滤波延迟。参数依据 [UM10204](https://www.nxp.com/docs/en/user-guide/UM10204.pdf)、[ST 的时序说明](https://www.st.com/resource/en/application_note/an4235-i2c-timing-configuration-tool-for-stm32f3xxxx-and-stm32f0xxxx-microcontrollers-stmicroelectronics.pdf)、[RM0433](https://www.st.com/resource/en/reference_manual/dm00314099-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 与 [G4 的 I²C 驱动能力选择](https://www.st.com/resource/en/product_training/STM32G4-System-System_Configuration_Controller_SYSCFG.pdf)。
* 高速示例 `settings={init=1,speed_hz=1000000}` 适用于时序可解的 v2 内核时钟。在 12 MHz 的 C031 构建用例中，默认边沿无法通过时序检查，测试额外假设各为 25 ns。优先选合适的内核时钟，避免为了通过检查填入不真实的边沿值。电压、上拉、引脚能力、时钟误差和对端 Fm+ 支持由项目核对。原生轮询推进、中断和 DMA 使用相同的初始化参数。当前没有高速模式实测速率。
* 分步恢复只复位本控制器，不在临界区试图脉冲解锁从设备。保持 SCL/SDA 为低的外设需独立处理。总线仲裁失败后不对其他主机发 STOP。外接设备、时序和实际恢复仍须集成验证。

### I²C 从机（Experimental）

以 Native 在一个控制器上预挂一次固定长度的请求。仅在有活跃事务时使能地址应答，完成或撤销后需要再次挂接。需要周期节拍、权限和支持时钟拉伸的外部主机。F407 配置如下。

```toml
# hardware.toml，PB6 和 PB7 分别复用为 I2C1_SCL 和 I2C1_SDA
[[devices]]
name = "I2C1"
pins = ["PB6","PB7"]
irq = 31
settings = { init=1, slave_address=66, speed_hz=100000, event_irq=1 }

# system.toml 的所属应用
permissions = [{device="I2C1",first=66,last=66,rights=["read","write"],exclusive=true}]
```

- C 用 `SsBusRequest req = { .tx_length=2, .rx_length=1, .data={0x10,0x20} };` 并调用 `ss_driver_i2c_start(SS_DEVICE_I2C1, 0x42, &req, 20)`。Rust 用 `HANDLE_I2C1.i2c_start_at(0x42, &[0x10, 0x20], 1, 20)`。此例先收一个字节，再等同地址重复 START 向外部主机发两个预设字节。应答内容在挂接时确定。使用现有总线轮询和取消接口。超时从请求开始计，包含等待外部主机的时间。
- 仅接收就把应答长度设为零，仅应答就把接收长度设为零。授权按本机收发方向，接收需要 read，应答需要 write。短包收发合计最多 64 字节。更大请求使用 `frame_bytes` 和分块接口，收发分别占独立的静态空间。移除 irq 和 event_irq 可用分步轮询，需要及时推进避免长时间拉伸时钟。
- IOC 的 OwnAddress 使用未左移的 8 到 119。非零值提示复核从机角色，如需主机请清空 SSStudio 的本机从地址。若还提供 OwnAddress1，需要等于两倍的 OwnAddress。这里不支持从机 DMA、十位从地址、双地址、广播、SMBus、禁用时钟拉伸、自动清总线和不定长协议。速率用于选择本地时序，实际 SCL 由外部主机给出。
- 老版本发送等待 BTF 或最后一字节 AF，之后确认总线释放。新版本核对 ADDCODE、方向、末字节 NACK 和 STOP。长度或方向不合约定时丢弃本次请求。撤销不会代对端发主机 STOP，复位验证失败时保持占用。对端须能终止当前帧并在收到重新就绪指示后重试。

参考 [RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=847) 和 [RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=1684)。[寄存器测试](../platform/stm32/src/bus/tests/target_i2c.rs)、[长帧测试](../platform/stm32/src/bus/frame/tests.rs)和 [ARM 制品记录](../tests/engineering/i2c-target.json)只覆盖离线条件。实板需核对拉伸容忍度、背靠背读写、对端提前终止、超时撤销与重新同步。

### I²C 占空比和输入滤波

- F1/F4 的快速模式可以选 `duty_cycle=2` 或 `16`，分别表示 SCL 的低高时间比 2∶1 和 16∶9。后者只接受大于 100 kHz 的请求。F411 支持最高 50 MHz 的整数 MHz APB1，参见 [RM0383](https://www.st.com/resource/en/reference_manual/rm0383-stm32f411xce-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=492)。F401 和其余已适配 F4 上限仍为 42 MHz，F1 为 36 MHz。
- `analog_filter=0/1`、`digital_filter=0..15` 分别选择模拟滤波和外设时钟周期数。F401、F411 使用 FLTR，参考 [RM0368](https://www.st.com/resource/en/reference_manual/rm0368-stm32f401xbc-and-stm32f401xde-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=504)。F103、F405、F407、F415 和 F417 不提供这两个开关。C0、G0、G4、H7 使用 CR1，在使能前读回，重新初始化后同样检查。所选型号的配置位置可查 `ss catalog --json` 的 `profiles[].i2c_filter`。
- v2 的时序计算计入显式滤波延迟。未指定时保留原默认值。手动关闭模拟滤波时应同步评估数字滤波，特别是 `digital_filter / fI2C` 小于 50 ns 或两种滤波均关闭的情况。配置通过不保证板上毛刺抑制或有效吞吐量。
- IOC 区分以 kHz 计的 `Speed` 和以 Hz 计的 `ClockSpeed`。当 `I2C_Speed_Mode=I2C_Fast` 与 `Speed=250` 同时存在时，输出 `speed_hz=250000`。另支持 `DutyCycle`、`Analog_Filter`、`I2C_Coeff_DF`、`I2C_Rise_Time` 和 `I2C_Fall_Time`。只提供原始 `Timing` 时需核对导入提示和目标速率。参考 [8 个 ARM 工程](../tests/engineering/i2c-filter.json)。

### 复核

[配置计算](../tools/config/src/routing/bus.rs)、[事件处理](../platform/stm32/src/bus/routed.rs)、[寄存器模型](../platform/stm32/src/bus/tests.rs)、[交叉编译夹具](../tests/engineering/bus_build.py)。参考 ST [RM0008](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf)、[RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)、[RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)、[RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)。新增路径的真实器件传输、超时、意外重启及 Cache/DMA 交互需要实板核对。

## 原生 DMA 短帧

下例在 `hardware.toml` 配置一个双向串口。PA2、PA3 需分别绑定 USART2_TX 和 USART2_RX，所选封装必须提供这组复用。可将 `dma_tx_slot` 删去改为自动分配。示例不与旧 `dma="..."` 同用。

```toml
[[devices]]
name = "USART2"
pins = ["PA2","PA3"]
settings = { init=1, baud=115200, idle=1, dma_tx=1, dma_rx=1, dma_tx_slot=7 }
```

在所属应用的 `system.toml` 带上 `permissions = [{device="USART2", rights=["read","write","dma"], exclusive=true}]`。只发时设 `direction=1`，删除 `read`、`dma_rx` 和 `idle`。只收时设 `direction=2`，删除 `write`、`dma_tx` 和 TX 槽位。单向模式只保留对应引脚。每个方向上限 64 字节，UART DMA 的有效载荷 7–9 位。同一条 RX 路径只能在 DMA 和 RXNE 中断中选一种。TX、RX 可以分别选择传输方式。

#### 只用一个 DMA 通道

在双向串口上保留 TX、RX 两根引脚。下表各行沿用 `init=1, baud=115200`，将所列选项追加到设备 settings。中断接收还需要在设备上分配匹配的 IRQ。使用 IOC 新建并启用设备时，双向串口会给同一应用独占读、写和 DMA 权限。现有工程手动更新权限，SSStudio 的开关只调整设备设置。

| 选择 | 发送 | 接收 |
|---|---|---|
| `dma_rx=1,dma_circular=1,idle=1` | `ss_driver_uart_send_try` | `ss_driver_uart_read_try` 读取环形数据 |
| `dma_rx=1,idle=1` | 同上 | `ss_driver_uart_dma_start`，tx_length 置 0 |
| `dma_tx=1` | `ss_driver_uart_dma_start`，rx_length 置 0 | `ss_driver_uart_receive_try` |
| `dma_tx=1,rx_irq=1,idle=1` | 同上 | `ss_driver_uart_read_try` 取中断队列 |

Rust 分别调用 `send_byte`、`receive_byte`、`uart_read_try` 和 `uart_dma_start`。异步调用用同一票据轮询或取消。每个控制器当前同时最多一个短 DMA 请求，独立的接收环可继续工作。未分配的 DMA 方向不能通过填入非零长度临时启用。取消单次请求时保留另一方向，TX 已交给硬件的部分需等待 TC。若传输无法安全停止则保留隔离。应用整体撤销仍停止接收并复位串口。见[跨系列工程和表项检查](../tests/engineering/split-uart.json)。

| 操作 | C | Rust |
|---|---|---|
| UART 发送、接收或同时收发 | `ss_driver_uart_dma_start(id,0,&request,ticks)` | `h.uart_dma_start(tx,receive,ticks)` |
| SPI 全双工，两方向长度相同 | `ss_driver_spi_start` | `h.spi_start` |
| I²C v2 读写或组合 | `ss_driver_i2c_start` | `h.i2c_start` |
| 取回或取消 | `ss_driver_bus_poll_try`、`ss_driver_bus_cancel` | `h.bus_poll_try`、`h.bus_cancel` |

通过 `dma_rx=1` 和 `dma_tx=1` 选择全双工 SPI 两个方向，I²C v1 和 v2 可选任一方向或同时启用。H743 的 I²C4 走 BDMA。应用调用应及时轮询。硬件自行移动已启动的数据，轮询推进重复 START、总线结束、片选释放和 IDLE 观察。IDLE 返回非空前缀时以实际长度为准。两次轮询间如果又来一帧，有合并或溢出的可能。连续长流可用字节中断环或下节循环 DMA，仍需适当调度。取消无法收回已发出的字节。

槽位 1 到 8 表示 DMA1 的通道 1 到 8 或 Stream 0 到 7，槽位 9 到 16 同理对应 DMA2。F103C8 只用 1 到 7。F407 的 CHSEL 由请求表给出，G474 和 H743 使用 DMAMUX1。请求表也记录尚未接入驱动的信号。给定硬件和配置，工具确定性地匹配可用资源，保留旧 USART2 TX 的硬连线或请求。冲突时配置拒绝。参考 [请求表](../platform/stm32/streams.toml)、[主机核查脚本](../tools/stm32/streams.py) 和 [7 个 ARM 构建结果](../tests/engineering/burst-build.json)。

每个启用方向保留一个 32 字节对齐的 64 字节缓冲区。核查器核对设备、所有者、请求、槽位、索引、符号长度和内核 RAM 界限。H743 的 DMA1/2 使用 AXI SRAM，BDMA 使用独立的 SRAM4，按发送或接收方向维护整个分配区的 Cache。错误或取消时关闭请求并确认通道停止。不能确认时保留事务并阻止复用。无物理测量，流控时序、勘误影响、总线负载和缓存一致性的最终结果仍需在用户接线下复测。

## SPI 和 I²C 中断

在已启用的 SPI 或 I²C 设备中指定 `irq` 并添加 `settings.event_irq=1`。例为 F407 SPI2 的 `irq=36`，I²C1 使用事件向量 `irq=31` 同时保留错误向量 32。具体值查[芯片表](../platform/stm32/silicon.toml)。事务接口和权限不变，不能同时请求同一实例的 DMA 传输。每次中断只推进一次事件处理，所有结果保存在已有票据关联的内核缓冲区内，不调用用户回调。发起线程必须在期限内取回。仍需轮询的情况包括 SPI 的 BSY、H7 的 EOT 保持时间和旧 I²C 的 STOP 释放。应用持续不取回会超时。取消时关闭设备中断源及对应 NVIC 线，清理本实例的待处理中断，无法确认时保留事务。

[事件构建](../tests/engineering/event-build.json)包括 H743 的普通 SPI 轮询和 DMA 复验。[布局复核](../tests/engineering/register-layout.json)将本地 ST CMSIS 与手工维护的寄存器偏移交叉检查。用 `python tests/engineering/register_layout.py --local 本地输入清单` 复现。导入器和 ARM GCC 分别对同一份供应商定义进行解析和编译，不属于独立审核。

### H743 SPI v3 偏移更正

`7e6ae48` 引入的普通 SPI v3 路径将状态寄存器看作 0x10、清除寄存器看作 0x14，旧寄存器模型也沿用了同样的假设。这会误读 IER 和尝试写 SR，传输可能无法推进。影响 H743 对应的普通 SPI 轮询和 `8a9fc77` 起的该 SPI DMA 路径。专用 QUADSPI 模块和其既往板载 Flash 读取不使用这套寄存器。依据 [ST H743 CMSIS](https://github.com/STMicroelectronics/cmsis-device-h7/blob/master/Include/stm32h743xx.h) 的 SPI_TypeDef，修正为 IER 0x10、SR 0x14 和 IFCR 0x18。新代码使用生成的常量。保留修订前的 bus-build 和 burst-build 记录用于历史追溯，原 H743 SPI 的模型及构建不可作为修订后制品的复验证据。新增测试核对只读状态、W1C 写入、保持时间和事件中断的区别。实板结果仍为 UNKNOWN。

## 显式 I²C 总线恢复

在已确认只有一个主机、引脚具备开漏与外部上拉的总线上启用。该功能用于从机未释放 SDA 的场景，操作可能改变从机状态，详见 [UM10204 §3.1.16](https://www.nxp.com/docs/en/user-guide/UM10204.pdf)。不支持多个主机竞争时通过 GPIO 强制接管。

```toml
# hardware.toml 的 I2C1 实例，SCL/SDA 仍按包型选择
settings = {init=1, speed_hz=100000, single_master=1, bus_clear=1}
# system.toml 的同一应用
permissions = [
    {device="I2C1", rights=["manage"], exclusive=true},
    {device="I2C1", first=82, last=82, rights=["read","write"], exclusive=true}
]
```

用 `ss_driver_i2c_recover_start(id,ticks,&generation)` 或 Rust `h.i2c_recover_start(ticks)` 启动，使用原总线轮询接口取回零字节结果或按代数取消。恢复占用该实例，普通从机地址权限不允许发起。配置限制为周期 tick 64 至 100000 Hz，超时以 tick 计。每次轮询最多推进一个阶段，间隔至少两个 tick。若每两 tick 轮询一次，可先给 100 tick 用于测试，仍应按实际调度间隔设置期限。

SCL 低时等待释放，不驱动高电平。两线空闲可直接结束。SDA 低时最多给出九个时钟，提前释放后生成 STOP。取消和错误清理恢复开漏复用、重装本实例的参数。无法确认设备退出忙状态时禁止复用。返回成功只表示本次恢复流程结束，调用方还需重新确认从机状态。旧同步接口的使用条件维持原限。参考[寄存器模型与逐步取消测试](../platform/stm32/src/bus/recovery.rs)和[ARM 构建及制品复核](../tests/engineering/recover-build.json)。外部上拉、时钟延展和实际从机恢复留待接线验证。

## UART 单线半双工（Experimental）

配置 `single_wire=1` 时只给控制器分配 TX 复用脚。外部线路需要上拉，终端约定发言顺序和转换间隔。驱动配置开漏，HDSEL 连接内部发送与接收路径，不同时使能 TE 和 RE。默认双向从接收开始。只发或只收可指定 `direction=1` 或 `direction=2`，仍然接 TX。不要把省略 RX 脚的普通 TX 工程误认为单线。

```toml
# hardware.toml，F407 的 USART2
[pins]
PA2="USART2_TX"

[[devices]]
name="USART2"
pins=["PA2"]
irq=38
settings={init=1, baud=57600, single_wire=1, event_irq=1, idle=1}
```

在 system.toml 为所有者授予独占读写权限，端点为 0。仅写权限用 direction=1。启用周期节拍。CubeMX 的 TX 引脚模式 `Half_duplex(single_wire_mode)` 可经 IOC 导入。不同传输方式的交接要求如下。

|方式|应用操作|交接条件|
|---|---|---|
|轮询|去掉 irq、event_irq 和 idle。调用原发送与接收接口|发送未完成时接收返回 WouldBlock，继续等待 TC。接收时有待处理数据或错误会拒绝转为发送，应先读取。新 IP 切换后若方向尚未生效，重试同一个调用|
|中断|例如 Rust 用 `HANDLE_USART2.uart_irq_start(&[0x55,0x33],3,30)`，C 用 `ss_driver_uart_irq_start` 传相同的长度。超时单位为 tick|先发后收。TC 之后才打开接收中断。例中最多接收三个字节，IDLE 可提前结束。可仅发或仅收|
|普通 DMA|以 `dma_tx=1,dma_rx=1` 替换示例中的 irq 和 event_irq，增加 dma 授权。按需保留 idle|一个请求只传一个方向。发送需同时满足搬运结束与串口 TC。若要立即接收应答，优先用一笔中断事务。DMA 两笔之间不保证保留对端提前发送的数据|

有方向确认位的 UART 可能需要重试尚未签发票据的 WouldBlock。交接期间不忙等。带后台 rx_irq 或循环 DMA 的接收仅允许单独接收。双向单线 DMA 不混用 CPU 轮询传输。不与 LIN、RS-485 DE、硬件流控、引脚交换或电平反相共用。单线不提供争用仲裁或碰撞检测。

参考 [F407 单线模式](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=999)及 [G4 低功耗串口](https://www.st.com/resource/en/reference_manual/dm00355726-stm32g4-series-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=1794)。[寄存器测试](../platform/stm32/src/native/wire.rs)和[编译记录](../tests/engineering/uart-wire.json)未接实体线。外部上拉及双方周转时间需由集成方确认，新增能力仍待实板验证。

## UART 中断收发

在 SSStudio 的串口卡片中选择“中断收发”，或在硬件配置中将 `event_irq=1` 写入该串口的 settings，填写对应 IRQ。以下示例针对 F407 的 PA2 和 PA3，需要在引脚表选择 USART2_TX 和 USART2_RX。

```toml
[[devices]]
name = "USART2"
pins = ["PA2","PA3"]
irq = 38
settings = {init=1, baud=115200, event_irq=1, data_bits=8}
```

启用周期节拍和权限检查，给一个应用独占读、写权限。只用一个方向时，可配单向引脚并只授权该方向。中断票据占用这个外设的事件向量，不与 `rx_irq` 队列、DMA 或 LIN 共用。默认按精确字节数收发。需要提前结束短报文时，在同一组 settings 中设置 `idle=1`，填写最大接收字节数。

| 调用 | C | Rust |
|---|---|---|
| 发、收或同时开始 | `ss_driver_uart_irq_start(id,0,&request,ticks)` | `h.uart_irq_start(tx,receive,ticks)` |
| 收取结果 | `ss_driver_bus_poll_try(id,generation,&packet)` | `h.bus_poll_try(generation)` |
| 取消 | `ss_driver_bus_cancel(id,generation)` | `h.bus_cancel(generation)` |

普通请求的发送和接收长度合计为 1 至 64 字节，在一块内核缓冲区内分开放置。9 位载荷使用小端双字节，奇数长度或超出位宽的数据会被拒绝。每次中断最多取一帧、写一帧。定长接收必须收满，发送必须等到写入最后一帧之后的 TC。若对端可能先发，开始前须保证没有上一条消息留在接收寄存器，协议边界由应用确定。

可选的 IDLE 方式仍使用原票据。第一帧之前的空闲不能交付空包。数据和 IDLE 同时出现时先记入该帧，旧版串口读 SR / DR，新版只写 IDLECF 清空闲标志。短报文也只交付完整数据字，实际接收长度从结果包读取。接收结束后不再为这笔请求收字节。若发送仍未完成，必须等到 TC 后才能轮询成功。超时先于轮询成功时丢弃整笔结果。IDLE 基于线路空闲，不能作可靠的协议分隔符，发送与下一笔请求之间要留出处理时间。连续无间隙的数据流宜使用 RX 队列或循环 DMA。参见 [IDLE 回归](../tests/engineering/uart_idle_irq.py)。

溢出和线路错误使整笔请求失败。取消、超时和撤销时屏蔽中断，复位并恢复该控制器，无法确认停止则保持隔离。已发出的数据无法收回，中途取消可能截断线上帧。高波特率或持续接收优先用 DMA，按实际时钟、中断干扰和接收间隔在板上复核。参见[交叉构建示例](../tests/engineering/uart_events.py)。

## UART 循环 DMA 接收

```toml
[[devices]]
name = "USART2"
pins = ["PA2","PA3"]
settings = {init=1, baud=115200, dma_rx=1, dma_tx=1, dma_circular=1}
```

按前文分配引脚和独占读、写、DMA 权限。只收时选 `direction=2`、`dma_rx=1`、`dma_circular=1`，只分配 RX 引脚及独占 read、dma。同一 UART 不能再启用 `rx_irq=1`。可加 `idle=1` 接收空闲线之前的不满半区数据。不使用同一条 DMA 请求收两次。

- 64 字节循环区按两条 32 字节 Cache 行划分。HT/TC 标志、剩余计数、USART 错误在复制前后校验。H743 先维护整块，接收中仅失效已完成半区的缓存，停止并确认通道静止后归还整块。仅内核接触 DMA 内存。一次读最多发布一个完整半区或上次单字节读取后的剩余部分。未设置 IDLE 时，不足 32 个字节的尾部等待后续数据。
- 启用 `idle=1` 后仍由应用周期性调用读取。若硬件报告空闲，且半区内有 1..31 个字节，先关闭 RX 请求并核对 DMA 停止及前后剩余计数，再拷贝尾部并从第一半区重装。旧系列不由 CPU 读取仍属 DMA 的 DR，新系列只清 IDLE 位。不稳定的交接、报错或丢失半区会尝试恢复并返回错误。已经发布的前缀不会因下一帧到达而重新输出。IDLE 只是提示，读取时间过晚可能合帧。两帧之间须给轮询、复制和重装留时间。连续满负载、无间隙链路优先完整半区模式。
- 用 C `ss_driver_uart_read_try(id,&packet)` 或 Rust `h.uart_read_try()` 接收，单字节接口同样从这份序列取数。应用可经独立 TX 槽用 `ss_driver_uart_dma_start`，必须把 RX 长度设为 0。发送取消只关 TX 请求，末位未发完不能宣告静止。接收器随应用停启，不随单次读请求释放。
- 读者需能在下一半区完成前取走数据。115200 波特、8N1 连续满速时，标称半区间隔约为 2.78 ms，须扣除拷贝、干扰和时钟偏差。在更高波特率下需重新规划调度。检测到半区覆盖时丢弃不能确认的内容，重置接收通道并报告 OVERFLOW。线路或通道异常返回错误，停止失败禁止直接重用。这里没有保证零丢帧。
- [模型](../platform/stm32/src/bus/burst/tests.rs) 和 [ARM 制品](../tests/engineering/ring-build.json) 以及[空闲尾包及混合模式构建](../tests/engineering/ring-idle.json)仅为离线记录。后续实体实验应覆盖低速尾包、连续跨半区、故意迟读、并行 TX 取消、热重启及开启 D-cache 的 H743。

## CubeMX 的 DMA 请求

`ss import-ioc board.ioc --json` 保留原始 `dma` 字段，并在 `dma_routes` 显示请求、物理槽位、通道或 DMAMUX 选择、循环模式及激活状态。用 `--enable USART2,SPI2` 等显式选择要投入运行的实例。驱动按芯片表核对方向、传输宽度、内存和外设递增、流和选择器。标准串口连续接收对应 `dma_circular=1`。特殊同步、双缓冲和总线突发等未建模属性需单独检查。IO 实例选择不会授予应用新的权限。物理槽位在完整工程中统一分配，独立控制器仍不得占用同一槽位。

### SPI 由应用管理片选

Standard 的主机模式允许 `settings.no_cs=1`。保留 SCK、MOSI 以及全双工 MISO，控制器使用内部软件 NSS，驱动不会拉动片选 GPIO。应用应独占控制器、获取相应 GPIO 权限，并在成功、超时、异常和退出时释放片选。不要将该设置与硬件 NSS、托管 CS 或按端点的格式覆盖混用。仅用于固定目标或应用自行编排的总线。需要跨应用仲裁时选择托管片选。

IOC 若明确给出 SPI 主机、未提供 NSS 引脚且选择软件 NSS 或省略 NSS，预览提出该设置并提示复核。不会根据 GPIO 名称推测外部片选。Protected 可保留未启用的注释，启用时要求改为托管片选并删除 `no_cs`，以便执行事务撤销检查。

### Armv6-M 单控制器 DMA

C031、C071、G071 分别使用 DMA1 的通道 1 至 3、1 至 5、1 至 7。DMAMUX 选择值由构建工具根据外设和方向固定，不能把请求号填写到 `dma_rx_slot` 或 `dma_tx_slot`。例如 USART2 的 RX 请求号是 52，C031 可指定 `dma_rx_slot=3` 或交由工具分配。UART、SPI 和 I²C 支持现有异步票据和内核私有缓冲协议。使用 DMA 需要周期节拍、独占设备和 DMA 授权。一次 SPI 全双工操作占两路。可在[工程脚本](../tests/engineering/compact_dma.py)中查看示例。

[目标复验](../tests/engineering/compact-dma.json)中 C031 的 Rust 串口示例需要 16876 字节 Flash，I²C 需要 18528 字节，因此选择 32 KiB 的 C6。16 KiB 的 C4 可先使用中断或轮询。实际容量以各自构建报告为准。

### H743 的软件 NSS

在 `no_cs=1` 和由 GPIO 控制 CS 两种模式中，SPI v3 主机均保持软件 NSS 和内部 SSI 高电平。硬件 NSS 则由控制器管理。参考 [ST 的 SPI 初始化逻辑](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Src/stm32h7xx_hal_spi.c)。原配置在不驱动 GPIO 时遗漏 SSI，寄存器模型已复现并覆盖初始化、收发、取消与再次提交。旧版 `no_cs` 的 SPI v3 运行结论需要重新验证。[三种传输路径](../tests/engineering/spi-ssm.json)只核查了 ARM 制品。Protected 仍需控制器或驱动管理 CS 的完整生命周期。

### I²C v1 的 DMA

F103、F401、F405、F407、F411、F415、F417 的可用 I²C 实例复用同一主机驱动。按封装引脚、静态分配的通道和设备授权选择。下例的权限只允许访问七位地址 0x3c。

```toml
# hardware.toml 的一条设备记录。先在 pins 表中给 PB6/PB7 分配 I2C1_SCL/I2C1_SDA
[[devices]]
name = "I2C1"
pins = ["PB6", "PB7"]
settings = { init = 1, speed_hz = 80000, dma_tx = 1, dma_rx = 1 }
```

```toml
# system.toml 的所有者
permissions = [{device="I2C1",first=60,last=60,rights=["read","write","dma"],exclusive=true}]
```

接口与分步传输相同。地址应答后才开放数据请求。TX 等待 DMA 完成和 BTF，组合访问再发起重复 START。RX 首字节即末字节时在地址事件处理 NACK，多个字节时使用 LAST。只有 STOP、控制器空闲和通道停止均确认后才发布接收缓存。若许可只有单个方向，请只开启对应的 DMA 开关，组合事务必须同时拥有读写和两个通道。地址与总线阶段由轮询推进，慢应用会延长占线。超时或取消无法回滚从设备已接受的数据。

依据 [RM0008](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=761)、[RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=859) 及本地 CubeMX 请求表。F405/407/415/417 的 [ES0182 §2.10.4](https://www.st.com/resource/en/errata_sheet/dm00037591.pdf#page=23) 记录了标准模式 88–100 kHz 重复起始时序限制，示例采用 80 kHz。其他芯片按自身勘误处理。[离线证据](../tests/engineering/i2c-v1-dma.json) 仅包括 IOC 生成、ARM 交叉构建与制品复核。物理从设备的 NACK、时钟拉伸和总线释放需上板核实。

### 单线 SPI DMA

沿用 `ss_driver_spi_start`。Rust 的 `spi_start` 只用于等长全双工，单线用 `spi_exchange_start(cs, tx, receive_bytes, timeout)`。单线模式只分配 SCK、MOSI 以及已选片选。配置 `half_duplex=1, dma_tx=1` 做发送，独占授权只需 write 和 dma。H743 的 SPI1 至 SPI6 还可以单独配置 `dma_rx=1`，对应 read 和 dma。两个方向都配置时，分别预留独立的 64 B 区，每一笔只能选择一个方向。单次传输后释放片选，不支持保持选中连续换向。

- 发送示例为 `spi_exchange_start(0, &[0x55, 0x12], 0, 10)`。在 H743 上，单线读取四个 16 位字使用 `spi_exchange_start(0, &[], 8, 10)`。驱动按帧设置 TSIZE，确认方向后启用 SPI，等待 EOT、TXC 和末位保护时间。
- [构建与拒绝测试](../tests/engineering/spi_single.py) 检查 DMA 分配、全双工与单线的权限差别、十六位数据、多片选以及由 IOC 创建的 F407 工程。当前实物未测。寄存器操作参考 [RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和 [CubeH7 HAL SPI 驱动](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Src/stm32h7xx_hal_spi.c)。

### 九位串口 DMA

串口已使用通用 DMA 路由时可设 `data_bits=9, parity=0, dma_rx=1, dma_tx=1`。按需设置 `idle=1` 或 `dma_circular=1`。9 位无校验以半字搬运，例如数据字 0x155 的两个字节依次为 0x55 和 0x01。若采用 8 位有效数据加校验，请配置 `data_bits=8` 和相应 parity，DMA 仍为字节。IOC 先换算有效位数，再核对内存和外设对齐。可对照 [ST 的 F4 UART DMA 说明](https://github.com/STMicroelectronics/stm32f4xx-hal-driver/blob/master/Src/stm32f4xx_hal_uart.c)。

- SSRTOS 接口的长度始终按**字节**给出。9 位时两个方向长度均为偶数，普通请求各自至多 64 B 即 32 个数据字。发送高字节的上 7 位必须为零，接收清除未用位。IDLE 短包只发布停稳后的完整数据字。DMA 的 NDTR 按数据字计数。
- 循环接收保留两个独立对齐的 32 B 半区，每半区 16 个九位数据字。整字读使用 `ss_driver_uart_receive_try` 或 Rust `uart_receive_word`。整段用 `ss_driver_uart_read_try` 或 `uart_read_try` 得到小端字节对。不要对九位载荷调用 Rust 的 `receive_byte`，超出 u8 的字会被消费并报告 OVERFLOW。
- 旧 `dma="..."` TX 通道及 `rx_irq=1` 为字节流。需要 9 位有效载荷时选择上述 DMA 方式、整字轮询或 `event_irq=1`。循环和 IDLE 模式有相同的重装空隙、及时消费要求和线路错误处理边界。参见 [交叉构建脚本](../tests/engineering/uart_dma9.py)。

## H743 的 BDMA

[RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 的 D3 外设采用第二个请求复用器。普通 DMA1/2 保留槽 1 至 16，BDMA 的 Channel0 至 Channel7 对应槽 17 至 24。配置时可省略槽号交给工具求解。每个方向静态预留两个完整缓存行。混合示例见 [CubeMX 输入](../tests/host/fixtures/h743-bdma.ioc)，使用 HSI 64 MHz 和实验假设 `--ldo`。实际供电方式须按板卡选择。

| 实例 | DMAMUX2 接收 | DMAMUX2 发送 | 使用接口 |
|---|---:|---:|---|
| LPUART1 | 9 | 10 | 串口异步收发、循环接收 |
| SPI6 | 11 | 12 | SPI 交换、单线分向 |
| I2C4 | 13 | 14 | I²C 写、读、重复起始 |

SSStudio 在引脚与外设页提供该实例可选的通道。导入器接受 `Bdma`、`BDma` 和 `BDMA` 前缀，也能按 `Dma` 中的真实 Instance 识别 BDMA。主动选择的方向、请求、位宽或通道冲突会阻止生成。工具端在本地核对 CMSIS、CubeMX 的 BDMA XML 和 HAL 请求常量。Native 不链接这些厂商源码。

- BDMA 从 0x38000000 起按启用方向保留各 64 B，仅允许内核中转。DMA1/2 的中转区仍在 AXI SRAM。链接时不装载 SRAM4 的初始内容，启动前置检查要求 D-Cache 关闭、BDMA 通道全部停止。按 [AN5342](https://www.st.com/resource/en/application_note/an5342-error-correction-code-ecc-management-for-internal-memories-protection-on-stm32h7-series-stmicroelectronics.pdf) 的 ECC 约束用对齐字写入这块预留区，随后按配置启用缓存。自定义启动器必须移交空闲外设、时钟和干净缓存，不能占用该区。当前不接受仿真或 DTCM 主存配置。
- 启动保持 SRAM4 和 BDMA 在普通睡眠下的时钟。活动的环形接收只确认单个半传输或完成标志。[ES0392 第 2.4.1 节](https://www.st.com/resource/en/errata_sheet/dm00368411-stm32h742xig-and-stm32h743xig-device-limitations-stmicroelectronics.pdf) 所述全局清除与传输错误冲突由停止确认和单标志确认规避。若无法确认停止，保留占用并阻止新事务。未配置同步触发、双缓冲、任意用户地址、后台 D3 低功耗采集或 MDMA 搬运。
- `image.json` 中的 `ram.loaded_or_reserved` 和容量指主 RAM。`dedicated_sram4_bytes` 是另行保留量，`all_banks_bytes` 和 CLI 的 `ram_reserved` 包括两者。检查器只接纳与实例计划完全匹配的不可执行、可读写、无初始载荷的 `.ss_bdma`。
- [交叉构建记录](../tests/engineering/bdma-build.json) 包括 C / Rust、Standard / Protected、混用、按需裁剪及错误制品拒绝。初次链接因 Rust 添加 `SHF_GNU_RETAIN` 被拒绝，经核对仅兼容这一保留标志。配置证明核对槽位、请求范围和索引分离。新范围均缺实板证据。接板时复核 SRAM4 冷启动、WFI、接收回绕、超时取消、外设 NACK、两域并发与缓存开启前后数据一致性。

### 串口引脚交换、反相和采样

G4、H7、C0、G0 当前适配的异步串口在初始化时设置 CR2。引脚仍填数据手册的信号名。以 G474 的 USART2 只发送为例，交换后 PA3 接外部接收端，工程不占用 PA2。

```toml
[pins]
PA3 = "USART2_RX"

[[devices]]
name = "USART2"
pins = ["PA3"]
settings = { init=1, baud=115200, direction=1, swap=1 }
```

- `swap` 交换 TX/RX 引脚，不交换 API、DMA 请求、授权或 RTS/CTS。`tx_invert`、`rx_invert` 反转对应电平。`data_invert` 在硬件内反转数据，`msb_first` 选择高位先传。内存中的字节或九位数据容器均不变。每个开关为 0 或 1，默认 0。
- `one_bit=1` 在有 RX 的 F4、C0、G0、G4、H7 普通串口选择单点采样。LPUART 和 F1 不支持。选用前核对线路噪声和接收容差。上述选项不与 LIN 或无引脚自测合用。
- IOC 可读 `SwapParam=ADVFEATURE_SWAP_ENABLE`、`TxPinLevelInvert=UART_ADVFEATURE_TXINV_ENABLE` 等显式参数及其关闭值。初始化标志本身不能说明是否启用。导入后核对所用方向、信号名和线路约定。参考 [ST 的 UART 定义](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Inc/stm32g4xx_hal_uart.h)和 [RM0444](https://www.st.com/resource/en/reference_manual/rm0444-stm32g0x1-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=1106)。
- 使用原有启动和收发接口。固件只在选用时编入附加读回检查，在使能前核实选中的位。复核见[寄存器模型](../platform/stm32/src/native.rs)和[工程测试](../tests/engineering/uart_signals.py)。外部反相电路、对端解码和时序尚需实测。
