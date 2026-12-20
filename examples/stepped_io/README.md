# F407VE 分步总线示例

本示例使用 Standard、HSI 16 MHz、1 kHz tick。一个应用包含两个线程。Rust 控制台从 USART2 中断队列取命令，调用 I²C 分步事务，或通过两个单槽消息队列请求 C 线程读 SPI 标识，再通过 USART2 DMA 输出结果。两个线程共享应用的设备权限和地址空间。

## 接线

仅适用于已确认相应引脚空闲、接口电平和器件指令兼容的测试板。不要直接用于接线未知或已连接其他设备的控制板。程序初始化时会配置所有列出的引脚。

|功能|引脚|外部条件|
|---|---|---|
|USART2|PA2 TX、PA3 RX|共地的 3.3 V USB 串口，交叉连接，115200 8N1，不使用流控|
|SPI1|PA4 CS、PA5 SCK、PA6 MISO、PA7 MOSI|低有效片选，模式 0，PCLK2 / 16，按最高位优先。外部 SPI NOR 需支持 0x9F 后返回 3 字节 JEDEC ID，并允许字节间停顿|
|I²C1|PB6 SCL、PB7 SDA|100 kHz，外部上拉。7 位地址 0x48，写指针 0x00 后允许重复 START 读取大端 16 位值|
|I²C2|PB10 SCL、PB11 SDA|与 I²C1 相同协议，独立总线|

## 使用

在已配置 SSRTOS 工具链的终端内创建工程。

```powershell
ss new "D:\Projects\Sensors" stepped_io
ss build "D:\Projects\Sensors"
ss verify "D:\Projects\Sensors"
```

CPU 仿真不包含此处所需外设，`ss test` 返回 SS512。自行完成接线和固件下载后，串口逐次发送单字节命令，收到上一行回复后再发送下一条。CR 和 LF 自动忽略。

|命令|操作|正常回复格式|
|---|---|---|
|S|片选保持低电平，连续交换 0x9F 和三个 0xFF|S=00xxxxxx|
|1|I²C1 组合读|1=0000xxxx|
|2|I²C2 组合读|2=0000xxxx|

每个 x 是一个十六进制数字。回复为八位十六进制数和 CRLF。错误保留 SsResult 的 32 位补码，`FFFFFFFC` 表示超时，`FFFFFFEC` 表示 I/O 错误。问号标记未知命令，叹号标记串口接收缺口。SPI 在未连接器件时也可能移出全零或全一，必须与器件的预期 ID 对照。

每笔总线操作和 DMA 发送的超时参数为 20 tick。发送结束前中断仍可接收数据，连续大流量可能溢出 64 字节队列。UART 发送失败后示例控制台退出，避免重发已部分生效的命令。实际产品还需定义协议帧、校验、恢复、设备状态和适合系统负载的超时策略。

详见仓库中的 [分步事务和接收契约](../../docs/STEPPED_IO.md)。
