# 注册本地 C 或 Rust 驱动包

注册包给应用增加可核对的源文件、初始化入口和设备需求。外部器件协议在应用里运行，片内寄存器操作由[官方片内驱动](DRIVER_DEVELOPMENT.md)承担。选择以下任一部署方式。

|部署|共享内容|适用条件|
|---|---|---|
|现有应用内的函数或线程|与宿主共用地址空间、设备授权和应用总预算|宿主接纳该驱动的全部行为。增设线程可分开栈和线程预算，不能缩小设备权限|
|独立驱动应用|应用独立链接，在自己的分区、预算和授权内运行。经[应用端口](SERVICE_GUIDE.md#查看本地总线)传递结果|希望限制外部代码能读取的内存和可访问的设备。Standard 需显式配置所需的时间约束|

复用时携带 [driver.toml](../examples/driver/driver.toml)、编译单元和头文件。导入后以 `hardware.toml` 和 `system.toml` 为配置依据。清单路径相对于工程，清单内部源码路径相对于清单文件，均使用 `/`。直接列入 `sources` 的私有代码没有这些包级检查。平坦 Standard 只适合整体受信任的代码。

分步控制器使用 `spi_start` 或 `i2c_start` 包接口，均按组合传输推导读写授权。总线事务轮询与撤销绑定原线程，不额外授予设备访问权。旧同步 SPI 和 I²C 包与所选分步控制器不兼容。中断连续接收通过 `uart_read_try` 请求独占读，独占范围是应用，同应用内的线程共享接收队列。见[分步总线](STEPPED_IO.md)。

## 先试现成的工程

```powershell
ss new temperature driver
ss driver list temperature
ss validate temperature
ss build temperature
ss verify temperature
```

[传感器线程](../examples/driver/sensor.c) 的 MAX6675 包已经注册到 Standard + MPU 工程。它要求 F407 的 SPI1 同步接口 `spi_transfer_word`，不能直接切到分步控制器或 Protected。`Max6675_WaitConversion` 在应用线程里等待 250 个 1 kHz 节拍，用于第一次采样前及相邻两次读数之间。[主机解码测试](../tests/host/max6675.c)枚举全部 65,536 种输入。QEMU 只检查示例启动，未测真实温度。

需要分步接口时，参见 [TMP102 独立工程](../community/tmp102/README.md)。F407VE 示例仅向 sensor 授予 I²C1 的七位地址 `0x48`，使用 `i2c_start` 发起组合事务。它使用 Standard + MPU，能示范分步 API、授权和撤销。移植到 Protected 仍要按目标重新配置分区、预算、窗口、构建策略并核对最终制品。

## 给已有应用装入驱动

以名为 `control` 的现有项目、其中名为 `sensor` 的应用为例。将示例的 `driver.toml`、`max6675.c`、`conversion.c`、`max6675.h` 放入 `control/drivers/thermo`。先在硬件配置中启用 SPI1，设置模式 1，分配接线，核对[示例配置](../examples/driver/hardware.toml)。包不能代替开发者选择引脚。`[kernel]` 启用 `mpu` 和 `enforce_permissions`，`[build]` 设置 `lto = false`，为应用设置对齐的 Flash、RAM 和栈。示例节拍为 1000 Hz。

```powershell
$path = 'drivers/thermo/driver.toml'
$review = ss driver add control $path --app sensor --grant --json | ConvertFrom-Json
if (!$review.ok) { throw $review.message }
$review.data.package
$review.data.added_sources
$review.data.added_permissions
$review.data.inventory
```

默认预览不改配置。`--grant` 明确要求提议缺失的端点权限，去掉后必须由现有授权覆盖全部请求。不会撤销原授权、修改其他应用的独占关系或自动启用硬件。检查清单、实际代码、接线、授权、许可和运行条件后，再用同一组参数应用计划。

```powershell
ss driver add control $path --app sensor --grant --apply --expect $review.data.plan
ss driver list control
```

计划标识覆盖两份原始配置、拟写配置、原清单和列出的编译单元。头文件和编译期间接依赖另在构建后纳入证据。修改任一计划输入都会使旧标识失效。`--apply` 通过编辑器的版本检测和备份机制写入 `system.toml`。配置备份在 `.ss/backups`，驱动源码仍由项目管理。不会运行安装脚本、下载依赖或执行包内程序。源代码在编译和设备执行前仍需审阅。

Studio 和 VS Code 共用 **应用与线程 → 驱动包**。选择应用，填入清单的相对路径，检查初始化顺序、操作、条件和新增授权。点击“加入草稿”时会再读一次源文件。保存后才会写入磁盘。VS Code 同时提供 `driver.toml` 的字段、接口枚举补全与悬浮提示。

## 清单约定

|项目|规则|
|---|---|
|`format`、`name`、`version`|格式 1，应用内唯一名称，三段十进制精确版本。不要使用范围或前导零。|
|`license`、`conditions`|许可证说明和至少一条人工核查的使用条件。`NOASSERTION` 表示没有给出许可结论，不能据此获得分发授权。|
|`targets`、`tick_hz`|列出兼容的完整芯片型号。若指定系统节拍，必须与项目一致。|
|`sources`|1 至 64 个相对清单位置的 C 或 Rust 编译单元。注册时展开为项目相对路径。头文件用源码相对路径包含。|
|`dependencies`|本应用中已注册的包名到精确版本的映射。先导入依赖。每应用最多 32 个包。构建按依赖排序，无依赖关系时按声明顺序。|
|`init`|可选无参初始化函数。使用大写字母开头的包名前缀及下划线。函数符号在整个系统中唯一。|
|`requires`|每项指定 `device`、`interface`、`first`、`last`，可选 `exclusive` 与必须在硬件中显式匹配的 `settings`。无外设需求时用空数组。|

接口名对应 `ss_driver_` 之后的部分。配置器推导所需的读、写或 DMA 权限。例如 `spi_transfer_word` 同时需要读写，`uart_transmit_async` 需要写和 DMA。现有一份授权必须完整覆盖一次调用。不会把不相邻的范围拼成更宽的权限。同一设备的不同授权共用一个设备句柄。另见 [清单 Schema](../sdk/schema/driver.schema.json) 和 [配置器](../tools/config/src/packages.rs)。

## 运行边界

C 应用包含生成的 `ss_drivers.h` 并调用 `ss_driver_package_init()`。Rust 通过 `include!(env!("SS_APP_CONFIG"))` 引入 `drivers_initialize() -> ss::Result<()>`。C 钩子签名为 `SsResult Name_Init(void)`，Rust 钩子导出固定 C ABI 的 32 位返回值。0 成功，其他值按 SDK 错误码处理。钩子需遵守此约定，ELF 无法判断 C 或 Rust 源级签名是否正确。

初始化在所属线程内按依赖顺序执行，首次失败立即返回。应用应安排唯一调用者，管理就绪发布、部分初始化后的清理和重试。只有明确配置的预算才会生效。Standard 和 Protected 注册包都要求 MCU 端口、MPU 和设备权限检查。F103C8 当前不能注册此类包。MPU 分离链接要求静态分区和禁用 LTO。Protected 还须满足[强制配置与制品核查](CONFIGURATION.md#选择运行模式)。

链接脚本保留声明的入口。独立复核器在所属映像检查 ELF 函数类型、全局定义、Thumb 入口和代码节边界。报告中的 `applications[].drivers` 列出链接位置及预期初始化顺序。制品核查不证明程序已调用过入口、源代码符合许可条件、处理函数能在截止期内完成或外部器件工作正常。

## 移除与复核

`ss driver` 提供 `add` 和 `list`。先检查依赖该包的其他包及调用点，再同步移除所属应用的包条目、专用源文件、专用授权及对应调用。保留其他功能依赖的授权。只删 `driver.toml` 不会卸载已注册驱动。若已无设备使用者，还需撤销硬件实例、引脚和外部器件描述，否则平台仍可能初始化该设备。重新执行 `ss validate`、`ss build` 和 `ss verify`，比对授权、应用 ELF、平台特性及资源变化。

在 SDK 源码树运行以下主机回归，均无需连接开发板。

```powershell
python tests/host/packages.py --matrix
python tests/host/tmp102.py --elf
```

[包管理回归](../tests/host/packages.py)把三项依赖逆序保存。平坦配置在校验、构建和仿真时均应被拒绝，MPU 配置分别构建和复核目标与仿真镜像。C 首次调用在第二项收到超时，第三项应跳过。Rust 重试后应顺序完成。另用同名数据符号确认链接器和独立复核器的拒绝路径，复核失败后保留上一次成功的构建。

[TMP102 回归](../tests/host/tmp102.py)检查主机解码、错误与撤销、配置计划和授权。`--elf` 还比较注册后、移除包但保留控制器、完全移除控制器三种配置的实际制品。
