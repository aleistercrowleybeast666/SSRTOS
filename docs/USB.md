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

权限中的 0 表示整个设备。会话绑定 Attach 的线程，未连接、错误设备、跨线程或未授权请求被拒绝。退出、重启、超预算等撤销路径检查当前所有者并撤去上拉、清地址使能、复位端点。读回未确认时保留占用并拒绝下次 Attach，直至撤销重试确认静止。PMA 或 FIFO 和寄存器由驱动管理，没有 DMA 和跨调用的用户地址。读写请求使用当前调用栈上的 68 字节记录。

## C071 的 USB_DRD_FS 设备模式

仅 Standard，PA11 和 PA12 使用和上例相同的专用 USB 信号与授权。检查实际端口供电、USB 线、VBUS 以及 PA9/PA10 重映射占用。选用的 [C071 设备定义](https://github.com/STMicroelectronics/cmsis-device-c0/blob/main/Include/stm32c071xx.h) 和 [ST USB 驱动](https://github.com/STMicroelectronics/stm32c0xx-hal-driver/blob/main/Src/stm32c0xx_ll_usb.c) 对应 2 KiB 包内存。使用 32 位读写，描述符位于固定起点。端点、会话和权限与 G474 共享。只使用前 384 字节，硬件支持的双角色、主机、低功耗和中断传输均未启用。

1. 选 C071，设置直接 HSI 48 MHz。时钟页要求 USB 为 48000000 Hz，通常使用独立的 HSIUSB48 和 USB SOF 自动校准。若板上有准确的 48 MHz 外源，也可选 HSE 并明确频率与旁路。当前轮询适配把 APB 最低值设为 16 MHz，这是软件验证范围。USB 专用振荡器与 CPU 默认的 48 MHz 振荡器互相独立，详见 [ST 的 C071 数据手册](https://www.st.com/resource/en/datasheet/stm32c071fb.pdf)。
2. 可从 [IOC 样例](../tests/host/fixtures/c071-usb.ioc) 创建，启用 `USB`，选择 `minimal`。向导只启动设备模式并生成独占授权，不生成主机栈或假设板卡已接线。`USB_DRD_FS` 的主机配置和显式关闭了所需时钟的配置会报告冲突。
3. [四个 ARM 构建](../tests/engineering/compact-usb.json)包含 C 和 Rust、两路时钟、包接口和 CDC。[原平台回归](../tests/engineering/usb-post-drd.json)覆盖 G474、F407 和 H743。主机模型逐包比较 0 至 64 字节，校验尾部填充、撤销、背压、复位和两套访问宽度。未接 USB 主机做实际枚举。

## F405、F407 和 H743 的 OTG_FS

PA11 与 PA12 都使用 AF10。F4 的 OTG_FS、H743 的 USB2 OTG_FS 使用片内全速 PHY。仅支持设备模式。供电、VBUS 在场检测和合法 VID/PID 由集成方提供。固件不驱动 VBUS，不启用主机功能，不从 IOC 复制 USB 中间件。外部晶振时钟和板级电源必须按实际设计填写。可对照 [ST AN4879](https://www.st.com/resource/en/application_note/an4879-usb-hardware-and-pcb-guidelines-stmicroelectronics.pdf)。

1. 在 SSStudio 时钟页选择 PLL_HSE，要求 USB 为 48000000 Hz。HCLK 至少 14.2 MHz。F4 使用 PLL1Q，H743 使用 PLL1Q 或 PLL3Q。配置按 HCLK 选择 USB 总线周转时间。名义频率校验不能证明实际晶振精度。
2. 在外设页启用 USB。数据引脚、设备名和权限同上。H743 额外要求设备 settings 明确 `usb_regulator=0`（外供 VDD33USB）或 `usb_regulator=1`（片内 USB 稳压器）。不能根据 MCU 型号猜测接线。CPU 的 LDO 确认和 USB 的供电确认相互独立。
3. 从 IOC 创建时只映射专用 OTG_FS 数据引脚。H743 在创建向导中选择 USB 供电，CLI 使用 `--usb-power external` 或 `--usb-power regulator`。当前驱动不接管 CubeMX 的 VBUS 引脚、中断、Host、HS、ULPI 或 DMA 配置。对照[离线 IOC 样例](../tests/host/fixtures/h743-usb.ioc)，预览命令如下。

```powershell
ss new UsbDemo protected_app --ioc tests/host/fixtures/h743-usb.ioc --enable USB --owner client --ldo --usb-power external --preview
```

创建时将末尾的预览选项换为 `--review` 和预览给出的摘要。这个示例只建立原生包级授权。需要 CDC 类时用 Standard 并加入下节的库配置。USB 不会自行连接，应用应先确认主机连接和供电条件，拔出时调用 Detach。板端集成还应保证 VBUS 断开时不会反向供电。

实现使用控制器自有的 128 个接收 FIFO 字和独立的 32、32、64 个发送 FIFO 字，不向外借出内存。一次正常 Poll 至多从硬件取一包，OUT 短缓冲可重试。端点撤销先断开，再检查 FIFO 与地址。不能确认时阻止接管。设备复位、STALL 和取消配置均有专用处理，恢复不表示能收回主机已接收的数据。启动前的强制设备模式稳定时间使用有界周期采样，计数器不可用时使用保守的读寄存器延时。不承诺低功耗暂停电流或硬件时限。

设计对照 [RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)、[RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)、[ST F4 LL USB](https://github.com/STMicroelectronics/stm32f4xx-hal-driver/blob/master/Src/stm32f4xx_ll_usb.c) 和 [ST H7 LL USB](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Src/stm32h7xx_ll_usb.c)。[IOC 回放](../tests/engineering/otg-ioc.json)、[ARM 制品](../tests/engineering/otg-build.json)和[寄存器模型](../platform/stm32/src/usb/otg/tests.rs)覆盖静态配置、端点数据路径和撤销。新控制器为 Experimental，尚无真实主机枚举、连续收发、掉线、恢复和重连证据。G474 共用会话的回归见[包级接口](../tests/engineering/usb-session.json)及 [CDC](../tests/engineering/cdc-session.json)。

## 包级接口

Standard 和 Protected 均可选择三项原生包调用，见 [API](API.md)。EP0 控制双向各 64 字节，EP1 通知 IN 8 字节，EP2 批量双向各 64 字节。地址取 USB 格式，IN 置位 0x80。同步调用每次最多复制一包，传输进展由应用轮询。写入成功仅表示设备已接受。接收缓冲不足时保留原包，零长度和无包分别用成功和 WOULD_BLOCK 表达。

- `ss_driver_usb_control` / `Device::usb_control` 的命令见 `ss_driver.h` 及 `ss::driver::UsbCommand`。命令参数默认 0。设置地址传 0 至 127，配置传 0 或 1，STALL 操作传完整端点地址。所有控制调用提供一个返回字。
- Poll 返回总线 RESET、SUSPENDED、RESUMED 或端点事件掩码，位 0、2 为 OUT，8、9、10 为 IN 完成，16 为 SETUP。IN 完成在轮询时确认，OUT 与 SETUP 在成功读包时确认。总线复位需应答 BusReset，暂停与恢复也应显式应答。SetAddress 在状态包完成后生效。配置前不开放非控制端点。
- `ss_driver_usb_read_try` / `Device::usb_read_try` 传端点及容量。写入使用 `ss_driver_usb_write_try` / `Device::usb_write_try`，包记录的 length 指定有效前缀。短包、整包后的零长度包以及主机请求应答由设备类处理。禁止在高优先级路径上反复忙等。
- 设备寄存器和 PMA 访问按 [ST G4 LL USB](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Src/stm32g4xx_ll_usb.c) 及本地 G474 CMSIS 对照。以 [RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和目标芯片勘误为准。当前驱动只读写半字，状态位按翻转写、完成位按写零确认，避免误清另一方向事件。

## 证据边界

`cargo test --frozen -p ss-core -p ss-stm32 -p ss-extensions --features ss-extensions/usb usb` 验证命令、端点、包长、背压、重新配置及断开故障。主机模型未覆盖物理层和全部硬件竞态。[ARM 测试](../tests/engineering/usb_build.py) 只核查接口和制品。待一次性实板验证还包括复位时在途数据、重复拔插、主机枚举、挂起和恢复、连续整包与短包，以及所有者停止和重新授权。HSI48 锁定和板级时序也要结合实际设计确认。没有进行 USB 合规认证。

## 可选 Standard CDC-ACM

在 SSStudio 选 `usb_cdc`，或运行 `ss new <工程> usb_cdc`。使用 `--mcu` 可选择目录所列的 C071 和 G474。已有 IOC 时用 `ss assess board.ioc --enable USB --json` 检查 `standard.templates.usb_cdc`。用 `ss new console usb_cdc --ioc board.ioc --enable USB` 生成。两步都补齐实际板级参数。F407 如实填写最低供电，H743 明确电源、USB 供电和时钟。时钟和角色确认后的[离线模板样本](../tests/engineering/starter-matrix.json)含 C071、F407、H743 的 IOC 制品。

参考[双语言回显示例](../examples/usb_cdc/README.md)。Standard 独占 USB 的应用加 `libraries = ["usb"]`，以 `client.c` 或 `client.rs` 作为唯一入口。两个例子默认用 0 作为 VID 和 PID，占位身份不会触发连接。应用开发者填写自己有权使用的标识。USB class、描述符、行编码等由应用中锁定的 usb-device 和 usbd-serial 实现，片内寄存器和包内存由 SSRTOS 原生 Rust 驱动处理。未选类库时不编译这些依赖。Protected 只开放原生包 ABI，仍拒绝未适配的应用库。

- C 引入 `ss_usb_cdc.h`，调用 `ss_service_usb_cdc_run`。回调在所有者线程内执行，不能跨回调保留帧。READY 表示主机已配置且当前未挂起，DTR 为主机给出的状态，RECEIVED 允许读取 rx（含零长度），TX_READY 允许填入 tx 并返回 SEND。CONTINUE 继续，STOP 退出后撤去上拉。未取走上一包或暂停期间仍可退出。STOP 不做长时间排空，使用前自行约定主机应答。
- Rust 的 `ss_cdc::with_port` 在栈上分配会话，`port.run` 为回调提供同样的事件和发包空间。也可在闭包中显式调用 `poll`、`read`、`write`、`dtr` 和 `baud_rate`。设备栈返回错误时检查断开结果。应用线程负责在重试之间让出 CPU。
- 每次处理至多一收一发，保留至多一包等待重试。暂时背压会停止取新 OUT 包，复位或取消配置丢弃待发包。示例 tick 为 1 kHz，C 每轮睡眠一个 tick。只用于适合轮询的场景，时延还取决于调度和主机。未实现高速模式、主机栈、任意复合设备、远程唤醒、免复制数据流或持续带宽承诺。

[CDC 交叉编译和独立制品检查](../tests/engineering/cdc-build.json)采用离线合成标识以防编译器常量折叠，检查 C 与 Rust 的入口和协议栈符号。未连接 USB 主机，未把临时标识写入示例。
