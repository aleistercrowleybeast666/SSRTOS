# 为 sensor 应用装入一个 TMP102 温度驱动

本例给出了独立工程和可拷走的 [驱动目录](drivers/tmp102)。注册前只运行空闲采样线程。注册后，该线程用一次分步 I²C 组合事务取回两个字节，将温度以 1/16 ℃ 为单位保存。系统配置选 Standard，开启 MPU、恢复和设备授权，关闭 LTO。驱动源文件只参与 sensor 的独立链接，在普通应用线程内运行。

这是社区包的实现示例。包和宿主应用共享同一地址空间、线程栈及授权。需要隔离其他业务代码时，为它保留独立应用，通过端口交付数据。它不能直接读写片内控制器，片内 I²C、引脚初始化和系统调用仍由平台与内核实现。清单中 `NOASSERTION` 表示尚无许可结论。发布前应独立审阅许可和代码。

## 先在副本中预览

从仓库根目录运行，使用已配置的 `ss` 和 Arm 工具链。这些命令只做本机构建和校验。**本工程的 hardware.toml 从一开始就启用 I2C1，空闲版启动也会复用 PB6、PB7。** 在实际硬件上运行前须逐项核对引脚、上拉电压和其他连接。

```powershell
$project = "target/tmp102-demo"
if (Test-Path -LiteralPath $project) { throw "请选择新的示例目录" }
New-Item -ItemType Directory -Path target -Force | Out-Null
Copy-Item -LiteralPath community/tmp102 -Destination $project -Recurse
ss validate $project
ss driver list $project
$path = "drivers/tmp102/driver.toml"
$plan = ss driver add $project $path --app sensor --grant --json | ConvertFrom-Json
if (!$plan.ok) { throw $plan.message }
$plan.data.package
$plan.data.added_sources
$plan.data.added_permissions
$plan.data.inputs
```

请核对 [清单](drivers/tmp102/driver.toml)、[源码](drivers/tmp102/tmp102.c)、[头文件](drivers/tmp102/tmp102.h) 和 [调用者](sensor.c)。预览应只添加 `drivers/tmp102/tmp102.c`，只为 sensor 添加 I2C1 端点 72 到 72 的独占读写授权。这里的 72 是 **7 位地址 0x48**。写用于选择温度寄存器 0，读用于接收数据。授权可以限制端点，不能限制在该端点上发送的每一条传感器指令。现有工程若已授权更宽范围，导入操作不会主动收缩权限。

不带 `--grant` 时，授权不足会报 SS339。带上后仅预览拟增加的授权，确认后再执行下列命令。`--expect` 核对计划涉及的配置、清单和编译单元。头文件另在构建证据中核对，须一并审查。

```powershell
$applied = ss driver add $project $path --app sensor --grant --apply --expect $plan.data.plan --json | ConvertFrom-Json
if (!$applied.ok) { throw $applied.message }
$applied.data.backup
ss driver list $project
ss validate $project
ss build $project
ss verify $project
```

注册只修改副本的 `system.toml`。在 `.ss/build/image.json` 中检查 `applications[0].drivers` 的包名、版本、入口和设备要求。`.ss/build/app_0/app.elf` 包含驱动函数。`.ss/build/evidence.json` 内的 `dependencies.sensor` 记录实际 C 文件和头文件。若项目目录还保留清单，输入清单也会记录它。独立验镜能检查构建记录和链接结果，无法确认外部器件的响应。

## 在自己的应用里使用

参考板为 STM32F407VET6，内部时钟 16 MHz，周期节拍 1 kHz。示例将 PB6 接 SCL，PB7 接 SDA，两线使用匹配板级电气条件的 3.3 V 上拉。TMP102 的 ADD0 接地，连续转换，未接 ALERT。芯片地址、温度格式及中断模式读寄存器对 ALERT 的影响见 [TI TMP102 数据手册 Rev. I，表 6-4、6-8、6-9 及第 6.4.5.2 节](https://www.ti.com/lit/ds/symlink/tmp102.pdf)。

1. 将 `drivers/tmp102` 放入工程，参考 [hardware.toml](hardware.toml) 声明分步控制器与接线。保留 `init = 1` 和 `stepped = 1`。这里指定了单一目标型号和节拍，换板应重新审查清单。
2. 确认 [system.toml](system.toml) 中的 MPU、设备权限、应用空间和栈配置，按上面的流程注册包。独立工程内的 `SS_DEVICE_I2C1` 仅用于判断这个应用是否已获授权。若其他代码也会申请 I2C1，请显式管理包调用，不能把该宏当作通用的包存在标志。
3. 在所属线程调用一次 `ss_driver_package_init()` 并检查返回值。示例的 `Tmp102_WaitFirstSample` 初始休眠 500 tick。它未检测器件就绪，也无法判断第一次读出的零值是否为真实温度。
4. 将 `Tmp102Reader reader = {.bus = SS_DEVICE_I2C1}` 放在线程内。每次调用 `Tmp102_TryRead(&reader, &sample)` 至多发起一次事务或推进一个事件。同一事务由同一线程持有，期间禁止覆写句柄或改变总线。超时从提交时算起，期限 20 tick。示例每次等待 1 tick 后再尝试，调度和外设延迟由集成者复核。
5. `TMP102_READY` 才写入输出，`TMP102_PENDING` 留待下次轮询。其余状态保留上次样本值。两字节帧按最低位区分 12 位和 13 位二补码，未用位或长度不符返回 `TMP102_BAD_FRAME`。以 `s_samples` 判断是否更新，`s_temperature_q4` 为有符号整数，`s_read` 和 `s_transport` 保留诊断信息。调试器应查看应用 ELF 中的这些局部符号。

示例遇错即停止采样，若 `reader.generation` 仍非零则调用 `Tmp102_Cancel`。取消返回 `SS_BUSY` 时保留代次，不启动替代事务。`s_cleanup` 仅在尝试清理时有效。超时或撤销不能逆转已发出的命令，也不能保证总线外部电平恢复。请在逐板测试中检查重复 START、读两字节后 NACK 和 STOP、断开器件、外部总线占用及恢复流程。实物温度精度与故障恢复尚未验证。

## 移除与裁剪

目前 CLI 提供 `driver add` 和 `driver list`。移除时在同一编辑中从所属应用撤销包条目、专用 `sources` 和专用 `permissions`，并移除相应调用。此示例只用一份授权，撤销后调用者会自动编译成空闲线程。若从注册后至今未修改其他内容，可用 `$applied.data.backup` 中的 `system.toml` 对照导入前版本。已有其他改动时应合并差异。删除可选 `driver.toml` 文件本身不会卸载驱动。

若确认没有其他使用者，还要单独移除 `hardware.toml` 中的 I2C1 实例、对应引脚和外设标注。再次执行 `ss validate`、`ss build`、`ss verify`。这一步才能同时去掉本例中的控制器代码和引脚初始化。保留设备配置时，平台仍会初始化该设备。

## 无板复现

在仓库根目录准备主机 GCC、Python 3.11 以上版本及已构建的 `ss`。可用 `SSRTOS_CLI` 指定可执行文件。`--elf` 另需 Arm 工具链和 `ss-verify`。

```powershell
python tests/host/tmp102.py
python tests/host/tmp102.py --elf
```

默认测试穷举全部 65,536 个两字节帧、其余 64 种 ABI 内长度和异常状态，检查实际 CLI 的授权预览、过期计划、配置拒绝和带版本校验的撤销。`--elf` 还会对注册、撤销后保留控制器、移除控制器三份配置顺序交叉构建和验镜，比较编译开关、私有符号、入口地址、头文件依赖与资源占用。全部操作只使用临时副本。主机协议替身未模拟电气信号、芯片时序和真实温度。
