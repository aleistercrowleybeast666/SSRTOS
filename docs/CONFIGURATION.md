# 两份配置文件

[hardware.toml](../examples/minimal/hardware.toml) 标识参考芯片、封装、板、CPU 频率及可分配内存。省略 `[clock]` 使用复位 HSI。静态 PLL、时钟来源与预算计时器计算见[STM32 平台](STM32_PLATFORM.md)。pins 将引脚映射到功能，devices 描述具体设备，IRQ 使用外部中断编号，不能重复占用。

[system.toml](../examples/minimal/system.toml) 描述两种模式、构建选项、静态应用、端口、服务和时序。统一 version = 1，未知字段、负容量和单位类型错误均拒绝。字段后缀 _bytes、_hz、_ticks 分别表示字节、赫兹和系统 tick。优先级 0 最高，31 最低。省略应用 threads 时自动生成 `应用名_main`，优先级 16，栈 1024 字节。

Schema 由 Rust 类型导出，使用 `cargo run -p ss-config --bin ss-schema` 再生。命令 `ss catalog --json` 从当前 CLI 的类型直接导出，离线文件和 VSIX 通过 `cargo run -p ss-config --bin ss-schema -- --check` 核对。JSON Schema 用于形状与提示，跨表规则由同一 Rust 校验器完成。资源的数学约束不应仅依靠前端控件。

端点用 `应用.端口`，主题引用用 `@主题`。一个输入只允许一个生产者。State、Event 和 Rpc 容量为 1，`shared = true` 仅适用于 State。每个应用最多 256 个端口，全系统最多 32 条连接。自定义[定长记录](RECORD_PORTS.md)要求两端类型、字节数和版本相同。Protected 的应用间连接不接受阻塞式溢出策略。

窗口对每个 CPU 按开始时间升序，无重叠，允许空隙。全工程最多 128 个窗口，设置正的 `frame_ticks` 时每个应用必须有窗口。预算与补充周期按 tick 配对，启用时满足 `0 < budget_ticks ≤ replenish_ticks ≤ 2147483647`。Standard 可用 0/0 关闭该账户。

## 选择运行模式

在 `system.toml` 顶层设置 `mode = "Standard"` 或 `mode = "Protected"`。两者使用同一套命令。版本成熟度单独管理。[配置器](../tools/config/src/validate.rs)对缺少的能力或必需字段给出诊断，不自动改用另一模式。

|检查项|Standard|Protected|
|---|---|---|
|目标|按[端口能力](PORTING.md)启用，F103C8 仅支持此模式|当前 F407、G474、H743 的已列出型号。需要 MPU、异常切换端口和高精度预算计时器，缺失或启用 tickless 报 `SS407`|
|内核|可选择 MPU、恢复、权限、窗口和预算|`mpu = true`、`recovery = true`、`enforce_permissions = true`、周期节拍、正的 `frame_ticks` 和静态窗口|
|应用和线程|平坦链接可选有界动态资源。MPU 工程使用静态分区，禁止 LTO|应用与线程都必须有非零预算和补充周期。线程还需正的 `deadline_ticks`，若声明周期则截止期不得大于周期。缺失或无效可报 `SS310`、`SS313`|
|分区|开启 MPU 后按应用分离链接|同样按应用分离链接。两种模式的 MPU 分区在实际布局时均要求 `flash_bytes` 和 `ram_bytes` 各至少 1024 B、为二次幂、对齐且留出内核和栈空间|
|构建|按功能选编译参数与检查|`opt = "0"`、`lto = false`、`lean = true`、`impact = true`，检查[工具链策略](../tools/profiles/protected-v1.toml)和最终制品。缺少强制选项时报告 `SS401`|

从[增量示例](../examples/incremental/system.toml)创建一个无引脚的 Protected 工程。示例使用 F407VGT6，示范性的 `wcet_ticks` 等声明不能直接用作其他工程的成本上界。

```powershell
ss new .\target\GuardDemo incremental
ss validate .\target\GuardDemo
ss build .\target\GuardDemo
ss impact .\target\GuardDemo --json
ss verify .\target\GuardDemo --json
```

检查 `.ss/build/image.json` 的 `mode` 和 `time_enforcement`。当前三板的 Protected 平台选择 TIM5 CH1，并保留外部 IRQ 50，配置设备占用其一报 `SS205`。Standard 的预算及 Protected 的 QEMU 代理采用节拍采样。仿真制品在 `.ss/simulation`，另用 `ss verify 工程 --simulation` 复核。`artifact` 范围的 PASS 仅覆盖该制品判据，工程时限和平台实测分别记录。见[验证范围](VERIFICATION.md)和[实际计费规则](TIME_PROTECTION.md)。

## 精简异常栈

`kernel.compact_stack = true` 表示在适用时将 Cortex-M 异常栈 MSP 预留设为 1,536 B。默认关闭，`minimal` 和 `f103` 模板显式打开。适用于 F103、F407、G474、H743，Standard 的单应用、1 至 2 个静态线程、`opt = "s"`、LTO 和周期节拍。允许直接通知。线程的周期、截止期、预算均为零，应用不监督其他应用，恢复策略为 `resume`。不适用于 MPU、动态对象、设备、驱动包、外部内存、缓存、扩展库、内核恢复、服务、端口、应用内 IPC 对象或按预算和时间窗口调度的项目。

添加这些功能时，构建器自动恢复 4,096 B 的常规预留，使用 MPU 时预留 16,384 B。配置偏好保留，最终采用值见构建报告 `image.ram.msp`。在 SSStudio 的内核设置中可切换，在资源报告中检查是否生效。非 ARM 移植有独立的栈布局。

精简模式在启动前填充异常栈并在首次派发及节拍检查低地址处的标记。检查发现损坏时执行停机处理。它不能阻止越界写入，也无法覆盖所有异常嵌套。更改中断、时钟或编译参数后需要重新评估栈深度。参见[体积对照](FOOTPRINT.md)和[实板测量](LATENCY.md)。

## 应用资源

源码路径使用工程内相对路径和 `/` 分隔符，仅含英文字母、数字、点、下划线和连字符，文件以 `.c` 或 `.rs` 结束。组件不能以点结尾，也不能使用 Windows 设备名，例如 `aux.c`、`CON`、`COM1.rs` 或 `lpt2.log.c`。源码路径错误报 SS309。`ss new` 在创建目录之前检查保留名，报 SS014。应用内部符号与文件名分开校验。

参考 [基础 IPC](../tests/simulation/ipc/system.toml) 及 [混合语言数据传输](../examples/frames/system.toml)。系统静态 IPC 合计最多 256 个。应用内对象名转换成大写后仍须唯一。在单个 `[[apps]]` 中可以添加以下配置。

```toml
ipc = [
  { name = "input", kind = "WaitSet", members = ["packet", "raw", "done"] },
  { name = "packet", kind = "Message", capacity = 258 },
  { name = "raw", kind = "Stream", capacity = 128 },
  { name = "done", kind = "Event" }
]
```

- Semaphore 的 capacity 是 1 到 65535 个令牌，initial 默认 0。Mutex 可选 recursive 和优先级 ceiling。Event 是 32 位标志。
- Queue 容量按 u32 项数计算，可选 reject、drop_oldest、block、fault。其他类型只接受默认 reject。
- Stream 容量 1 至 65535 B。Message 容量 3 至 65535 B，包含每条 2 B 的小端长度前缀。单次读写最大 256 B。至少保留 258 B 才能装下一个最大消息。
- Pool 例如 `{ name = "slabs", kind = "Pool", capacity = 3, block_bytes = 64 }`。capacity 按块数计算，单池至少 1 块，系统最多 256 块。每块 4 至 1024 B，大小是 4 B 的倍数。应用内提供池时，各线程入口大写后仍须唯一。载荷计入所属应用的 RAM 配额。在报告中见 `ipc_pool_base` 和 `ipc_pool_payload`。[示例与内存布局](../examples/blocks)
- Event 可以增加 `links = [{target="ready", mask=3, bits=4, all=true}]`。要求本次发布与来源掩码相交。`all` 默认为 false，启用后还要求全部掩码位均已置位。目标必须是同一应用的 Event。全系统最多 512 条，禁止重复和回路。[顺序与示例](EVENTS.md)
- WaitSet 按声明顺序为同应用的 Semaphore、Queue、Event、Stream、Message 和 Pool 编位。必须精确匹配 1 至 32 个不重复的名称。顺序影响 ABI，不能嵌套。等待集自身无读写容量。示例中 packet、raw 和 done 的掩码分别为 1、2、4。
- 资源报告中 `ipc_queue_payload` 和 `ipc_byte_payload` 是预留数据字节数，`ipc_wait_sources` 是等待集累计成员数。内核控制信息另计，`ram.compiler_layout.ipc` 包含内核对象、队列与环形数据和块池控制记录。块池的数据另行放在应用可写内存。开启等待集后需要重新评估中断延迟。详见 [API](API.md)。

[动态资源](../tests/simulation/dynamic/system.toml) 仅 Standard 可用。总额度至少覆盖 heap_bytes、stack_bytes、每个分配槽 24 B、每个对象槽 96 B 和每个动态线程 128 B。槽的估算是保守的额度检查，最终开销以实际 ELF 为准。线程栈均分，8 字节对齐。allocations 限制同时存活的私有堆分配次数。entries 是应用自己的候选入口。

## 服务与命令

可运行配置见 [Shell 模板](../examples/shell/system.toml) 和[服务开发指南](SERVICE_GUIDE.md)。在 `[services]` 下用 `shell` 指定控制台应用。它的 `supervises` 必须列出可控目标，目标还须有 `shell_control = true`。此限制同时应用到控制台直接发出的生命周期变更请求。仅监督可查看故障，不能据此从控制台重启目标。`shell_admin` 允许注册管理类自定义命令，控制台还要监督该命令所属应用。连接 UART 的人可使用编入该固件的全部命令。现场部署时应关闭开发控制台或另做接入控制。

每项 [[commands]] 填写 app、command、handler、help。可选 argument = "u32" 和 admin = true。命令为两个词，例如 sensor scale 后跟十进制参数。命令必须由独立应用处理，处理函数签名见 [sensor.c](../examples/shell/sensor.c)。从该应用线程调用生成的 dispatch_try。命令等待上限为一秒或两帧加一 tick 中较大者，最多 INT32_MAX tick。控制台栈需容纳调用者缓冲和解析器，示例保留 8 KiB。

work_queue 为每应用槽数 0..16。watchdog_ticks 和 watchdog_apps 配合使用，启用时要求固定 tick。parameters 最多 32 项，owner 决定读写权，minimum、maximum、initial 均为 u32。filesystem 只启用随控制台编入的只读文件集，files 最多 16 个文件，每个不超过 512 UTF-8 字节。log 和 trace 默认关闭。

Standard 的 Rust 应用可显式选择 `libraries = ["fat", "udp", "update"]` 的子集，生成器按应用用 Cargo.lock 独立编译 ss_extensions。未选功能不编入该库。Protected 不接受此类扩展，报 `SS329`。静态 Shell、日志、工作队列等服务按选中的配置和相应限制单独检查。`debug_snapshot` 仅支持指定的 Standard 目标，见[在线查看](INSPECTION.md)。

选择 `fat` 后，可在用户态通过[固定容量内存盘](../examples/telemetry)或者[H743 只读扇区适配器](../examples/sd_fat)打开文件。选择 `fat` 不会自动授予设备权限。卡访问另需[硬件配置和扇区范围](SD_READ.md)。

## 命令行及双向编辑

运行 `ss help` 查看支持的选项。--json 在标准输出返回一个 UTF-8 对象，成功时 ok 为 true，结果在 data。失败时 ok 为 false，包含 code、message 与可空的 diagnostic。语法错误和线程字段错误可定位至值，跨字段约束定位至最接近的表。行列从 1 开始，列按 Unicode 字符计。退出码 0 表示成功，2 表示结构化配置错误，4 表示其他 SS4xx 验证或证据错误，1 表示其他错误。未知或重复选项拒绝执行。

|命令|用途|
|---|---|
|doctor --strict、catalog|检查工具、已装 Rust 目标，列出可用模板、芯片及生成的 JSON Schema|
|new 路径 模板|从 examples 的独立工程新建，目标必须为空|
|editor 工程|读取两份原文 raw、归一化 model、分区及 revision。语法损坏仍返回原文和 diagnostic|
|draft 工程、save 工程|从标准输入读取 revision 与 raw 或 model。可附带上次有效的 base 原文来保留尚未写盘的注释。draft 只预览，save 校验后保存|
|scaffold 工程|预览尚无源文件的单文件应用，--apply 仅创建新源文件，不重写已有代码。多文件、动态、定制命令需手工指定入口|
|configure、validate|读取和检查两份文件。configure 展开默认值，validate 适合持续集成|
|generate、build、test|生成配置表，构建真实固件，或单独构建仿真固件并运行|
|analyze、verify、impact、report|查询调度或资源、复核结果、检查变更及读取报告，可加 --simulation|
|realtime 工程|独立检查声明的时间假设。`--check` 重新运行 Lean，`--strict` 要求条件时限证明，`--require-latency` 要求周期采样停止模型条件成立。均不推导实际芯片 WCET|
|inspect|读取已发布的 [SSD1 线程与故障快照](INSPECTION.md)，要求普通构建通过复核并指定 cmsis-dap。仅在明确执行时访问硬件|
|identify、observe|使用 --adapter cmsis-dap 时识别目标或读取台架的观测区。先预演，实际连接需要明确确认|
|flash、debug、monitor|默认只打印预演计划，需显式确认才能接触硬件|

编辑器保存时复查磁盘 revision，拒绝覆盖外部改动。两个原文件保留在工程 .ss/backups 中。每个文件单独原子替换，第二个失败会尝试恢复第一个。跨文件不提供断电事务。修改普通字段时尽量保留原格式与注释。增加或删除复杂表可能触发单文件重新排版，建议通过版本控制审阅差异。配置内容应为 UTF-8，每个文件最多 4 MiB。

`ss migrate 工程` 只预览，可加 --apply。V0 是明确的兼容输入约定，必须显式标为 version 或 schema_version 等于 0。转换 clock_hz、flash_kib、ram_kib、tick_rate_hz、opt_level 与线程 stack_words，KiB 乘 1024，字长按 32 位处理。冲突字段、未知版本、数值溢出和未满足 v1 约束都会中止。不推断缺失的模式与权限。v1 重复迁移保持不变。

### 实验 CPU 选择

SSStudio 和 VS Code 工作台以 CLI 的 catalog 为准。选择 amp 时只提供 virt 运行入口。使用 esp32c3 或 esp32s3 模板后，目标页列出晶振、片内数据与指令 RAM，两项容量固定。构建页分别列出 RISC-V 或 Xtensa 的编译器和对应的 Espressif QEMU。调试页只提供仿真和两份启动结果，不提供外部设备访问。资源页按 CPU 列出静态线程和栈地址。对已有 PCB 更换型号时，先检查残留的设备、权限、线程或服务配置，改为实验类型不会自动删除项目数据。参见 [多核说明](MULTICORE.md)。

## ARM 自检终点

普通工程的 `ss test` 确认首次调度、至少一条线程入口和随后三个节拍。需要完成特定业务断言时，在 system.toml 增加独立表，或在构建页启用应用自检。

```toml
[self_test]
expected_faults = 0
```

C 源文件包含 ss_test.h，在 `#if SS_SIMULATION` 下调用 `ss_arch_simulation_end(code)`。Rust 使用 `#[cfg(ss_simulation)]` 下的 `ss::finish_test(code)`。结束调用不返回。使用 0 表示本例全部判据达成，非零数值标明第一个失败步骤。仅在线程里调用，测试入口不能出现在普通目标固件。不要用应用自报的状态作为独立安全证据。

GDB 只在本机回环地址连接本次启动的 QEMU，禁用启动脚本和自动加载，不启用半主机。脚本中的断点都来自已检查 ELF 的数值地址。自检要求线程确已启动、返回码为 0，且进入硬件故障处理函数的次数恰等于 expected_faults。支持 0 到 32。非零要求同时启用 MPU 与恢复。预算耗尽、软件拒绝等由应用检查，独立于这个计数。错误次数、缺少终点、超时、内核致命错误和先前未声明的结束都会中止。查看 `.ss/simulation/simulation.log` 中的 FIRST、THREAD、FAULT、RESULT。包含时间约束的 ARM 自检使用 QEMU 执行轨迹记录线程入口，从 `entry-trace.log` 抽取 PC 后与 `debugger.log` 的启动、故障和结束标记按先后交叉核对。其他 ARM 自检通过 GDB 入口断点观察线程。handler_pc 是异常处理函数地址，原始故障 PC 应通过 ss_kernel_fault_read 读取。ESP 和 virt 采用各自的串口终点，不接受这个 ARM 表。

### 可选周期采集

`[kernel]` 的 `cycle_trace` 默认关闭。仅在 F407、G474、H743 的 Standard 配置下，已启用 MPU、采用主 SRAM、关闭 D-cache 且未开启 tickless 时接受，错误组合可报 `SS332`。选择后仅普通构建包含内核周期采样和 `SS_CYCLE_TRACE=1`。仿真和普通关闭时均为 0。`image.json` 的 `cycle_trace` 给出 SSC1 记录地址与 1872 字节长度，未链接时为空。参见 [基准工程](../examples/benchmark/README.md)。

### 逐节拍调度记录

`[kernel]` 的 `schedule_trace` 默认关闭。启用时预留 28,704 B 私有内核 RAM，记录前 1024 个 SysTick 及随后首次分派。需要 Standard、F407/G474/H743、MPU、正数主帧、固定节拍、主 SRAM，并关闭数据缓存及 `cycle_trace`。不合法组合可报 `SS334`。`ss test` 生成 `.ss/simulation/schedule.bin`，同时在报告中提供已提交前缀的计费与事件计数。`ss cycles` 在指定 CMSIS-DAP 时支持实板调度采集，默认只预演。详见[逐节拍复核](DISPATCH.md)。

### 作业和预算记录

- `kernel.job_trace` 用于 [Standard 周期作业](JOB_TRACE.md)。要求上述主帧、静态周期任务、MPU、主 SRAM 和固定节拍环境，关闭 D-cache、内核恢复、`cycle_trace` 与 `schedule_trace`，错误组合报 `SS340`。
- `kernel.budget_trace` 用于 [Protected 实板结算区间](TIME_PROTECTION.md#b3-实板区间实验)。要求预算比较端口、主 SRAM 和关闭 D-cache，错误组合可报 `SS332`。显式启用后额外预留 16,480 B，`ss test` 拒绝代理执行并报 `SS512`。关闭记录不会关闭物理预算比较。两种记录都会改变受测路径的时间和资源开销。

### 显式时间假设

`[kernel.latency]` 可整体省略。填写时十三项均为必填的非负整数，仅适用于采用周期 SysTick 的 Cortex-M 工程。这里声明的是采样模型的成本，不能替代 Protected 硬件比较路径的 Δ。以下按单位分组，可参考[示例](../examples/realtime/system.toml)及[推导过程](REALTIME.md)。

| 字段 | 单位与范围 |
|---|---|
| `min_cpu_hz` | 假设下界，Hz，正数且不超过 hardware.toml 的 cpu_hz |
| `stop_limit_ns` | 可接受的采样加切换上界，纳秒，正数 |
| `max_intervals_per_budget` | 单次补充间隔内最多允许的执行片段数，正数，同样作用于应用总额度 |
| `delivery_cycles`、`masked_cycles`、`higher_irq_cycles` | 事件传递、屏蔽等待、其他可干扰中断的累计上界，单位均为 CPU 周期 |
| `exception_cycles`、`tick_body_cycles`、`dispatch_cycles` | 异常进出、节拍和记账、选择和上下文切换的最大成本 |
| `fpu_cycles`、`mpu_cycles` | 浮点与内存保护附加成本，启用对应路径时必须为正 |
| `memory_cycles`、`contention_cycles` | 存储器失速、总线及并发争用的成本 |

屏蔽、异常进出、节拍、切换和存储器项都要求正值。假设不能取样本均值。对整个不可中断区间、所有重入次数、最坏缓存状态和可能的总线主设备都应给出来源。非法设置返回 SS333。判据不成立时可以生成诊断，`--strict` 与 `--require-latency` 用于在集成测试中拒绝此类结果。

## 可复用驱动

`TIM1`、`TIM2` 的 `settings.internal_pwm = 1` 仅限不分配引脚的已启用实例。`period_us` 取值 2 到 65535。配置和启停权限见[定时器说明](TIMER_CONTROL.md)。

`apps.permissions` 需要明确指定硬件中已启用的设备及其权限，范围和方向见[设备授权表](DEVICE_PERMISSIONS.md)。SPI、I²C、ADC 在 Protected 中自动分步处理。Standard 可显式选择 `stepped = 1`。串口中断接收通过 `rx_irq = 1` 单独选择。分步控制器和中断接收需要实际外设，代理运行报 `SS512`。Protected 中 SDIO、SDMMC1、QUADSPI 须使用[具名的分步存储所有者](STORAGE.md)。原始命令和识别接口保留在 Standard。见[分平台支持范围](DRIVER_DEVELOPMENT.md)。

`[[apps.drivers]]` 保存已展开的驱动包。`ss driver list 工程` 查看，`ss driver add 工程 路径/driver.toml --app 应用名` 预览。只有附加 `--apply` 才会另存原配置并写入结果。`SS336` 检查元数据和编译单元，`SS337` 检查同一应用的精确依赖顺序，`SS338` 检查目标、节拍和接口，`SS339` 检查实际授权。详见[示例及字段](DRIVER_PACKAGES.md)。

## 逻辑设备和 CubeMX 再导入

物理设备留在 `hardware.toml`，可以给应用和驱动包约定一个稳定名字。以下片段适用于已确认 PB10、PB11、0x3C 的 F407 屏幕，其他板卡先核对接线。硬件表和逻辑映射分别描述两件事。

```toml
[bindings]
display = "I2C2"

[pins]
PB10 = "I2C2_SCL"
PB11 = "I2C2_SDA"

[[devices]]
name = "I2C2"
irq = 33
pins = ["PB10", "PB11"]
settings = { init = 1 }
```

在 `system.toml` 对应 `[[apps]]` 下使用同一逻辑名。`first` 和 `last` 为闭区间，此处 60 是 7 位地址 0x3C。

```toml
permissions = [{ device = "display", rights = ["write"], first = 60, last = 60, exclusive = true }]
```

C 使用生成的 `SS_DEVICE_DISPLAY`，Rust 使用 `HANDLE_DISPLAY`。物理 ID、权限、端点、独占关系、驱动能力、配置证明和 ELF 核查均按实际 I2C 控制器处理。映射名大小写折叠后必须唯一，不能覆盖物理或系统保留名，也不能通过另一个别名间接映射。权限和驱动包中的需求名称保持一致。替换芯片时修改绑定、引脚和实例，重新验证设备契约及应用权限。

### 先预览，再采用

```powershell
$project = "lab"
$source = "lab/cubemx/board.ioc"
$proposal = ss import-ioc $source $project --json | ConvertFrom-Json
$proposal.data.changes | Format-Table field,current,incoming,resolution
$proposal.data.clock_review
$proposal.data.unknown
$proposal.data.conflicts
if ($proposal.data.can_apply) {
    ss import-ioc $source $project --apply --review $proposal.data.review --json
}
```

第一次导入默认只声明外设。用 `--enable USART2,I2C2` 显式选择初始化的实例，预览和写入需提供相同选项。未知字段连同行号保留在报告。导入器记录 DMA、NVIC、引脚及可识别的参数，保留内核向量和系统节拍所有权。HAL 启动文件、回调、IRQ 优先级不会自动安装。仅有 HCLK 数值而没有源选择时，报告 `incomplete` 并保留原时钟。显式源无法适配或已有频率矛盾时，`unsupported` 阻止直接采用，可在核实后显式 `--keep-clock`，只合并其他字段。时钟树作为一个整体处理，见[平台说明](STM32_PLATFORM.md)。

已采用的 IOC 投影保存在 `.ss/ioc/<摘要>.json`，由 `hardware.toml` 中的 `external."ioc.baseline"` 引用。要在另一台机器延续三方合并，带上对应快照。缺失时原配置按人工修改保护，快照损坏返回 SS616。只改本地的值继续保留，只有 IOC 更改的值显示为新增、更新或删除。两边都改过同一字段时列出冲突并拒绝写入，保留原板名、分区、缓存、逻辑绑定和 `system.toml`。可手工处理冲突，也可显式加入 `--prefer local` 或 `--prefer ioc` 后重新预览，确认冲突项全部采用同侧的值，再带相同选项和新 `--review` 写入。无效设备、地址、授权或已失配的绑定仍会被配置检查拒绝。

导入源、原工程、选择项和提案共同决定复核摘要。预览后任何一侧再修改需重新预览，过期写入返回 SS617。变更前保留 `.ss/backups` 下的原始两份配置。读取与编译参考工程相互独立。`ss import-ioc file.ioc --out candidate.toml` 仅向新文件输出提案，禁止覆盖已有文件。

## 选择 STM32Cube HAL 或 LL

新工程建议用 [按控制器选择的向导和 CLI](STM32_VENDOR.md)，可预览、复核并固定一份本地快照，原生驱动和厂商模块可按实例混用。以下为旧项目直接指定源文件的兼容方式，限制仅适用于未声明 `vendor.backends` 的配置。

`cubemx/` 默认仅供参照。`ss import-ioc` 不会把目录加入编译。Standard 的可信 C 应用可在 `hardware.toml` 中显式选择轮询组件。以 F103C8、应用 `blink` 和未接负载的 PA0 为例，把下面的表合并到同名配置中，删除顶层空的 `devices = []`，路径按实际工程调整。

```toml
[pins]
PA0 = "GPIO_Input"

[bindings]
sensor_input = "GPIOA"

[[devices]]
name = "GPIOA"
pins = ["PA0"]
settings = { init = 0 }

[vendor]
api = "HAL_LL"
owner = "blink"
devices = ["sensor_input"]
includes = ["cubemx/Core/Inc", "cubemx/Drivers/STM32F1xx_HAL_Driver/Inc", "cubemx/Drivers/CMSIS/Include", "cubemx/Drivers/CMSIS/Device/ST/STM32F1xx/Include"]
sources = ["cubemx/Drivers/STM32F1xx_HAL_Driver/Src/stm32f1xx_hal_gpio.c", "cubemx/Drivers/STM32F1xx_HAL_Driver/Src/stm32f1xx_ll_gpio.c"]
```

- `api` 还可选 `HAL` 或 `LL`。编译器为所属应用设置芯片宏和相应的 `USE_HAL_DRIVER`、`USE_FULL_LL_DRIVER`。由集成方提供同版本 CMSIS、驱动、`*_hal_conf.h`、授权信息和适合板卡的 GPIO 时钟使能及初始化。组件允许表见 [vendor.rs](../tools/config/src/vendor.rs)。允许一种组件名称只代表可请求编译，具体芯片还要具备设备描述、所需头文件和被引用符号。
- HAL 要求周期节拍且 `tick_hz` 整除 1000。生成的 `SystemCoreClock` 取静态 CPU 频率。`HAL_GetTick` 返回毫秒并按 32 位回绕。正值 `HAL_Delay` 向上取整后补一个节拍，长等待分块，零立即返回。仅支持已启动并可休眠的普通线程。不要从中断、临界区或启动阶段调用，接口无法上报睡眠失败。
- 只选择 `init = 0` 且没有 IRQ 和 DMA 的设备。不得同时启用原生初始化。禁止引入 `main`、启动文件、向量、HAL 自有节拍、系统时钟和 NVIC 实现。`arm-none-eabi-gcc-nm` 在链接前检查 C 对象的外部定义，包括 LTO 和弱符号。直接写寄存器或头文件内联操作不受符号检查保护。使用前须审查时钟树、异常、引脚和共享资源，应用代码仍处于 Standard 信任域。MPU、强制设备权限和 Protected 工程使用受控的 `ss_driver_*` 接口。
- `ss build` 后检查 `.ss/build/vendor.json` 的所有者和实例、`commands.json` 的编译顺序、`evidence.json` 的依赖。`ss verify` 独立复核依赖文件和制品。选中头文件目录的变更可使证据失效。未选中的 CubeMX 示例和 `main.c` 不会进入构建。`ss test` 不仿真厂商寄存器。
- `python tests/host/vendor.py` 检查拒绝路径与时间换算。另用 `--f1 <STM32Cube_FW_F1_V1.8.7> --h7 <STM32Cube_FW_H7_V1.12.1>` 直接指定本机包目录，可在临时工程中交叉编译 GPIO。两者只证明相应编译、链接与制品检查，未接线验证 HAL 事务。仓库不分发这些包。
