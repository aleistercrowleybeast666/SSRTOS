# USB Device 和 CDC

## 原生 G474

选择 G474 系列中有 PA11 和 PA12 的适配封装。D− 接 PA11，D+ 接 PA12。使用片上 USB FS 外设的专用连接和内部上拉，不把它当通用 AF 输出。配置时禁止同一引脚兼作 FDCAN、串口或 GPIO。G4 以 HSI48 和 CRS 的 USB SOF 校准为当前设备时钟方案。显式时钟树选择 USB 的 HSI48。应用还需确认 PCB 的连接器、VBUS 检测与供电约束，在允许连接时才发起 Attach。外设初始化后保持断开。

```toml
# hardware.toml
[pins]
PA11 = "USB_DM"
PA12 = "USB_DP"

[[devices]]
name = "USB"
pins = ["PA11","PA12"]
settings = { init = 1 }
```

```toml
# system.toml 的所有者 [[apps]] 下。kernel.enforce_permissions = true
permissions = [
  { device="USB", rights=["read","write"], first=0, last=0, exclusive=true }
]
```

权限中的 0 表示整个设备。会话绑定 Attach 的线程，未连接、错误设备、跨线程或未授权请求被拒绝。退出、重启、超预算等撤销路径检查当前所有者并撤去上拉、清地址使能、复位端点。读回未确认时保留占用并拒绝下次 Attach，直至撤销重试确认静止。PMA 和寄存器由驱动管理，没有 DMA 和跨调用的用户地址。读写请求使用当前调用栈上的 68 字节记录。

## 包级接口

Standard 和 Protected 均可选择三项原生包调用，见 [API](API.md)。EP0 控制双向各 64 字节，EP1 通知 IN 8 字节，EP2 批量双向各 64 字节。地址取 USB 格式，IN 置位 0x80。同步调用每次最多复制一包，传输进展由应用轮询。写入成功仅表示设备已接受。接收缓冲不足时保留原包，零长度和无包分别用成功和 WOULD_BLOCK 表达。

- `ss_driver_usb_control` / `Device::usb_control` 的命令见 `ss_driver.h` 及 `ss::driver::UsbCommand`。命令参数默认 0。设置地址传 0 至 127，配置传 0 或 1，STALL 操作传完整端点地址。所有控制调用提供一个返回字。
- Poll 返回总线 RESET、SUSPENDED、RESUMED 或端点事件掩码，位 0、2 为 OUT，8、9、10 为 IN 完成，16 为 SETUP。IN 完成在轮询时确认，OUT 与 SETUP 在成功读包时确认。总线复位需应答 BusReset，暂停与恢复也应显式应答。SetAddress 在状态包完成后生效。配置前不开放非控制端点。
- `ss_driver_usb_read_try` / `Device::usb_read_try` 传端点及容量。写入使用 `ss_driver_usb_write_try` / `Device::usb_write_try`，包记录的 length 指定有效前缀。短包、整包后的零长度包以及主机请求应答由设备类处理。禁止在高优先级路径上反复忙等。
- 设备寄存器和 PMA 访问按 [ST G4 LL USB](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Src/stm32g4xx_ll_usb.c) 及本地 G474 CMSIS 对照。以 [RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和目标芯片勘误为准。当前驱动只读写半字，状态位按翻转写、完成位按写零确认，避免误清另一方向事件。

## 证据边界

`cargo test --frozen -p ss-core -p ss-stm32 -p ss-extensions --features ss-extensions/usb usb` 验证命令、端点、包长、背压、重新配置及断开故障。主机模型未覆盖物理层和全部硬件竞态。[ARM 测试](../tests/engineering/usb_build.py) 只核查接口和制品。待一次性实板验证还包括复位时在途数据、重复拔插、主机枚举、挂起和恢复、连续整包与短包，以及所有者停止和重新授权。HSI48 锁定和板级时序也要结合实际设计确认。没有进行 USB 合规认证。

## 可选 Standard CDC-ACM

在 SSStudio 选 `usb_cdc`，或运行 `ss new <工程> usb_cdc`。参考[双语言回显示例](../examples/usb_cdc/README.md)。Standard 独占 USB 的应用加 `libraries = ["usb"]`，以 `client.c` 或 `client.rs` 作为唯一入口。两个例子默认用 0 作为 VID 和 PID，占位身份不会触发连接。应用开发者填写自己有权使用的标识。USB class、描述符、行编码等由应用中锁定的 usb-device 和 usbd-serial 实现，片内寄存器和包内存由 SSRTOS 原生 Rust 驱动处理。未选类库时不编译这些依赖。Protected 只开放原生包 ABI，仍拒绝未适配的应用库。

- C 引入 `ss_usb_cdc.h`，调用 `ss_service_usb_cdc_run`。回调在所有者线程内执行，不能跨回调保留帧。READY 表示主机已配置且当前未挂起，DTR 为主机给出的状态，RECEIVED 允许读取 rx（含零长度），TX_READY 允许填入 tx 并返回 SEND。CONTINUE 继续，STOP 退出后撤去上拉。未取走上一包或暂停期间仍可退出。STOP 不做长时间排空，使用前自行约定主机应答。
- Rust 的 `ss_cdc::with_port` 在栈上分配会话，`port.run` 为回调提供同样的事件和发包空间。也可在闭包中显式调用 `poll`、`read`、`write`、`dtr` 和 `baud_rate`。设备栈返回错误时检查断开结果。应用线程负责在重试之间让出 CPU。
- 每次处理至多一收一发，保留至多一包等待重试。暂时背压会停止取新 OUT 包，复位或取消配置丢弃待发包。示例 tick 为 1 kHz，C 每轮睡眠一个 tick。只用于适合轮询的场景，时延还取决于调度和主机。未实现高速模式、主机栈、任意复合设备、远程唤醒、免复制数据流或持续带宽承诺。

[CDC 交叉编译和独立制品检查](../tests/engineering/cdc-build.json)采用离线合成标识以防编译器常量折叠，检查 C 与 Rust 的入口和协议栈符号。未连接 USB 主机，未把临时标识写入示例。
