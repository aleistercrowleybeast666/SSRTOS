# 分步总线事务与连续串口接收

[接线示例](../examples/stepped_io/README.md)展示 C、Rust 两线程如何读 SPI 标识和两个 I²C 传感器，再由串口返回结果。以下支持范围限于仓库的 STM32 默认时钟、引脚表和官方片内驱动。外部协议、设备复位、断电后的安全状态和最大可容忍的字节间隔由使用者验证。

## 选择和授权

|功能|平台与路由|启用方式|授权|
|---|---|---|---|
|SPI1|F103、F407。PA4–PA7，模式 0..3，8 位 MSB 优先，SCK 为 PCLK2 / 16|Standard 选择 `settings={init=1,stepped=1}`。Protected 对已启用的 SPI/I²C 自动采用分步模式|片选 0，同条 read + write|
|I²C1、I²C2|F103、F407。PB6/7 或 PB10/11，100 kHz，单主机及合规外部上拉|与 SPI 相同。分步模式拒绝 GPIO 总线清除 `bus_clear=1`|0x08..0x77 未移位七位地址。纯读需 read，纯写需 write，组合事务需同条 read + write|
|UART 中断接收|F103、F407、H743 的 USART1 或 USART2，G474 的 USART2。USART1 为 IRQ37，USART2 为 IRQ38|一个工程最多一个连续接收实例。显式指定 `irq` 和 `settings={init=1,rx_irq=1,baud=115200}`，按数据库配齐接线|端点 0，独占应用 read。该应用内多个线程共享同一队列|
|UART 异步发送|F407、G474、H743 的 USART2，见各器件数据库的固定 DMA 路由|显式配置 dma，保持周期 tick，缓冲区必须位于对应 DMA 可访问 RAM|同一应用 write + dma。中断接收可以同时工作|

分步总线要求周期 tick 和设备权限检查，串口中断接收要求设备权限检查。旧 SPI 与 I²C 单字节、单字接口保留在未选择分步模式的 Standard 配置。切换后对同一控制器调用旧接口会返回 SS_UNSUPPORTED，旧驱动包也会在配置检查时拒绝不兼容的接口。原始 SD 命令和 QUADSPI 识别依赖同步轮询，当前只在 Standard 提供。分步 SD 扇区读取的适用范围另见 [SD 说明](SD_READ.md)。

新驱动包清单可选择 `spi_start`、`i2c_start`、`uart_read_try`。前两项声明组合事务并推导读写权限，最后一项必须声明 `exclusive=true`。仅读或仅写的 I²C 应用可直接配置对应方向的权限。轮询、撤销按原始线程、应用、设备和代次检查，不能由另一线程接管。社区代码与外设协议仍在应用地址空间运行。

## 事务和错误

C 调用者在当前线程的活跃栈上创建 4 字节对齐的 `SsBusRequest` 与 `SsDriverPacket`。请求为 76 字节，包含三个 u32 和 64 字节数据。结果为 68 字节，包括一个 u32 和 64 字节数据。内核检查完整栈范围，提交时仅拷贝发送前缀，成功后回填 generation。完成时仅覆盖接收数据及长度。未声明的数据尾部无意义。Rust SDK 在栈上建立同样布局，返回的 `DriverPacket::bytes()` 只暴露有效前缀。

|C 接口后缀|Rust Device 方法|语义|
|---|---|---|
|spi_start|spi_start|长度 1..64，收发等长。PA4 拉低后保持。每个发送字节前核对本地锁存器，最后一字节接收后在 TXE 且非忙时确认仍选中再释放。整个事务有一次片选|
|i2c_start|i2c_start|每方向 0..64 字节，总长至少一字节。先写再读时只发一次重复 START 和一次最终 STOP|
|bus_poll_try|bus_poll_try|每次最多推进一个硬件事件。SS_WOULD_BLOCK 需要在同一线程继续调用。SS_OK 才交付完整结果|
|bus_cancel|bus_cancel|请求放弃该笔事务。已在总线上发生的操作不可撤销|
|uart_read_try|uart_read_try|取环形队列中已收到的前缀。旧 uart_receive_try 从同一队列取一个字节|

- 超时参数为 1 到 tick_hz 个 tick，从提交开始按内核时钟计。提交成功后不会后台连续移出所有字节。应用要在时限内主动轮询。暂停应用仍会计时，每个控制器至多保留最近一笔超时结果，覆盖更早结果后旧代次返回 SS_STALE。
- 每个物理控制器只有一个在途槽。授权成功后才检查占用，其他获准的操作可收到 SS_BUSY。完成、撤销或超时会收回槽。外设停机确认失败会隔离原槽并保留所有权，原发起者或应用清理路径可以再次撤销。停止或重启应用先清理所有独立通道，任一清理失败都会阻止不安全的资源复用。
- SPI 不保证时钟无间隙，计时器超时或撤销时可提前释放片选。I²C 使用 BTF 保持和最后三个字节的 ACK、POS、STOP 序列。轮询间隔可能延长 SCL 低电平。仲裁丢失、NACK、总线错误等返回 SS_IO。放弃事务时仅复位本控制器并读回本地状态。外部从机可能继续拉低总线。若线路保持忙，新请求返回 SS_BUSY，不自动产生恢复脉冲。
- UART 每次中断最多收一个字节。64 字节环满后再收到字节，或硬件 ORE 置位，记录 SS_OVERFLOW。其他接收线路错误记录 SS_IO。接收器停止以限制中断负载。应用先取走此前有效数据，再读取一次缺口状态，硬件重新使能成功后恢复接收。状态缺口不代表准确丢字节数。应用停止会清空旧字节，重新启动会重新设置接收器。
- TX DMA 使用单独的 64 字节内核副本、事务和完成槽。提交返回后可以修改原请求缓冲区。完成通知表示 DMA 读完数据，最后一位可能仍在移位。队列容量和中断优先级需要结合项目的波特率、数据突发、屏蔽时间和窗口间隔评估。以 115200 8N1 计算，64 字节约为 5.56 ms 的连续到达量，硬件接收寄存器可能更早溢出。

## 成本、边界和证据

[同步等待审查](DRIVER_TIMING.md)列出各控制器的等待点、确认阈值和复核命令。[调度适配器](../arch/arm/driver/serial.rs)在 SVC 内部使用 PRIMASK 串行化授权、最多 64 字节的拷贝、一个事件或局部复位。每次 SysTick 最多检查已配置的三个总线槽。无就绪标志时，主机模型中单次分步轮询只采一次状态寄存器，不出现等待整段传输的循环。G4/H7 在开关接收器时每次最多采 16 次 REACK，始终保留 TX 请求。复杂度与授权列表长度、拷贝长度及启用设备数有关。这些计数只说明源码和寄存器模型中的有限操作数。机器码耗时、总线仲裁、存储器等待、异常入口和外设时钟还需在目标平台单独测量或界定。

|证据|可核对的内容|
|---|---|
|[事务](../driver/src/bus/tests.rs)、[接收](../driver/src/uart.rs)|拒绝未授权、跨线程和陈旧代次，时钟回绕、超时、隔离、队列回绕及缺口顺序|
|[SPI、I²C 模型](../platform/stm32/src/bus/tests.rs)、[USART 模型](../platform/stm32/src/uart_rx.rs)|单次片选、组合读写、关键尾字节序列、错误后复位、无引脚约束、DMA 发送状态不变|
|[配置与镜像测试](../tests/host/stepped_io.py)|拒绝错误路由、权限和包声明。矩阵构建核对裁剪和 C/Rust 接口，改变四个设备标志、五个 SVC 操作码要求独立验证器拒绝|
|[双应用负载](../tests/hardware/stand/stepped)、[解码器](../tests/hardware/stepped.py)、[离线复核](../tests/host/stepped_stand.py)|实板记录须来自已授权台架。合成记录仅用于验证解码器，CPU 代理对启用这些外设的工程返回 SS512|

```powershell
cargo test --locked --offline -p ss-driver -p ss-stm32 --all-features --lib
python tests/host/stepped_io.py --matrix
python tests/host/stepped_stand.py --matrix
```

专用无引脚台架只在三块指定 M4/M7 板上测试内部 USART2 TX DMA 与 RX 空读，在 F407VE 额外测试 SPI1 寄存器移位、取消和超时。两个应用每帧确认上轮完成、队列顺序、同级应用越权拒绝和活性。F407 内部 SPI 路径禁用 CS 的所有 GPIO 访问。G474、H743 专用无引脚 USART2 通过 RXINV 将空置输入的低电平作为空闲条件，保留错误检测。普通接线使用默认极性。该台架不能证明真实串口输入数据、外部片选波形、I²C 从机行为、线缆电气条件或任意负载下的时间上界。

### 外部接线验收

1. 核对示例中的接口与目标，逻辑分析仪接 SPI1 CS/SCK/MOSI/MISO。要求整笔 4 字节读期间恰有一个低脉冲、32 个时钟且 ID 与器件一致。另测 1 和 64 字节及中途取消。
2. 分别验证两个 I²C 总线。记录 START、地址方向、写前缀、重复 START、最后字节 NACK 和 STOP。涵盖接收 1、2、3、4、64 字节，断开从机后不得发布旧结果。保持外部忙时要求有限返回并能在恢复后再次访问。
3. 用带序号的已知载荷覆盖 RX 连续到达、TX DMA 重叠、超出队列容量、应用暂停和重启。要求容量内顺序正确，过载可检测，重启后旧数据不可见。保留固件哈希、接线、时钟、采样间隔、负载和原始波形，另行计算相应场景的实测延迟。

寄存器顺序可与 ST 公开的 [F1 I²C](https://github.com/STMicroelectronics/stm32f1xx-hal-driver/blob/master/Src/stm32f1xx_hal_i2c.c)、[F4 I²C](https://github.com/STMicroelectronics/stm32f4xx-hal-driver/blob/master/Src/stm32f4xx_hal_i2c.c)、[F4 SPI](https://github.com/STMicroelectronics/stm32f4xx-hal-driver/blob/master/Src/stm32f4xx_hal_spi.c)、[G4 USART](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Inc/stm32g4xx_ll_usart.h) 和 [H7 USART](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Inc/stm32h7xx_ll_usart.h) 对照。它们仅供核对寄存器语义，未引入这些 HAL 源码或构建依赖。
