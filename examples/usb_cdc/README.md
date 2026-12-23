# USB CDC 回显

`ss new <目录> usb_cdc` 创建 G474RE 的 Standard 工程。也可在 SSStudio 的模板中选择 usb_cdc，在目标芯片下选择支持的 G474 或 C071。例如 `ss new console usb_cdc --mcu STM32C071RBT6` 使用 HSIUSB48。已有 IOC 时可改用 `ss new console usb_cdc --ioc board.ioc --enable USB`，F407 和 H743 还需核对外部时钟和供电选项。默认用 client.c。若选择 Rust，在 system.toml 中将 sources 改为 ["client.rs"]，保留 libraries = ["usb"]。两者只编译其中一个。

使用所选源码里的 VID 和 PID 变量填写有权使用的标识。默认值 0 会在连接之前退出，编译和离线检查无需任何 USB 身份。硬件需连接 USB FS 的 PA11/DM、PA12/DP，确认板级供电和 VBUS 处理。不要和占用相同引脚的其他外设一起使用。

示例等待配置，每个调度周期最多回送一包。电脑端可打开设备串口，分别发送短包、64 字节整包和连续数据，按已知长度比对。回显按 USB 包工作，不自行添加字符或零长度结尾包。CDC 的波特率只是主机的请求值。无主机读取时的背压可能使 OUT 暂停接收。实际枚举和数据测量仍待实板。

工程需匹配 Rust 和 ARM 工具链。本机复制模式自带锁定的依赖。Protected 可选择包调用，当前构建策略不允许此第三方 CDC 类库。详见 SDK 的 docs/USB.md。
