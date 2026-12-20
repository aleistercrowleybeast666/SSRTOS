# 注册本地 C 或 Rust 驱动包

已审阅的应用私有函数可以列入 `sources`。社区驱动优先使用下文的受控注册包，平坦 Standard 不适合混合信任代码。需要在多个项目中复用时，提供 [driver.toml 清单](../examples/driver/driver.toml) 和源文件。注册后可以移除清单。构建、编辑和复核以 `hardware.toml` 和 `system.toml` 为准。所有路径相对于工程，使用 `/`。

分步控制器使用 `spi_start` 或 `i2c_start` 包接口，均按组合传输推导读写授权。中断连续接收通过 `uart_read_try` 请求独占读。轮询与撤销绑定原线程，不额外授予设备访问权。旧同步 SPI 和 I²C 包与所选分步控制器不兼容。见[分步总线](STEPPED_IO.md)。

## 先试现成的工程

```powershell
ss new temperature driver
ss driver list temperature
ss validate temperature
ss build temperature
ss verify temperature
```

[传感器线程](../examples/driver/sensor.c) 的包已经注册。`Max6675_WaitConversion` 在应用线程里等待 250 个 1 kHz 节拍，然后才允许第一次采样。它也用于相邻两次读数之间的等待。帧解码在主机上枚举全部 65536 种输入。QEMU 只检查示例的启动，不提供 MAX6675 的物理测量。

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

初始化在所属线程、权限和预算内按顺序执行，首次失败立即返回。应用应安排唯一调用者，控制何时向其他线程发布就绪状态，自行处理部分初始化、重试和恢复。普通函数库、内部驱动线程及独立驱动应用都可以使用此方式。注册包在 Standard 和 Protected 开发工程中均须使用 MPU。缺少 MPU 的导入、手动清单和降级配置都会被拒绝。先前单镜像示例须按上文迁移。同一应用内的包共享权限与地址空间，要进一步隔离应分应用并使用端口。直接加入 `sources` 的任意代码无法自动判定来源。单镜像 Standard 只适合整体受信任且经集成方审查的程序，不具备应用隔离保证。

链接脚本保留声明的入口。独立复核器在所属映像检查 ELF 函数类型、全局定义、Thumb 入口和代码节边界。报告中的 `applications[].drivers` 列出真实链接位置及预期初始化顺序。它不证明程序已经调用过入口、源代码符合许可条件或运行时间满足截止期。正式 Protected 依然不可用。

```powershell
python tests/host/packages.py --matrix
```

测试把三项依赖逆序保存。平坦配置在校验、构建和仿真时均应被拒绝，MPU 配置分别构建和复核目标与仿真镜像。C 首次调用在第二项收到超时，第三项应跳过。Rust 重试后应顺序完成。另用同名数据符号确认链接器和独立复核器的拒绝路径，复核失败后保留上一次成功的构建。
