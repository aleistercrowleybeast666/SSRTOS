# SSRTOS 系统服务与本地应用开发

先在仿真里读写一个参数、暂停和重启应用、检查消息去向，再选择串口或只读快照。本文命令在 Windows 的 SDK 根目录执行，使用已有的编译器、QEMU、Python、`ss` 和 `ss-verify`。`ss new` 的目标目录应当尚未存在。示例工程只演示相应能力，实际设备的接线、操作权限、资源预算和故障后动作由集成者决定。

## 不接板先跑两个例子

```powershell
. .\scripts\env.ps1
$env:SSRTOS_CLI = (Get-Command ss.exe).Source
ss new .\target\ServiceDemo services
ss validate .\target\ServiceDemo
ss test .\target\ServiceDemo
ss verify .\target\ServiceDemo --simulation
ss build .\target\ServiceDemo
ss verify .\target\ServiceDemo

ss new .\target\BusDemo bus
ss test .\target\BusDemo
ss verify .\target\BusDemo --simulation
```

两个自检的预期输出都是 `RESULT 0 FAULTS 0`。`ss verify --simulation` 检查仿真制品，省略该选项则检查普通制品。修改源代码、工具或配置后重新构建相应制品。

- [services](../examples/services/README.md) 使用 Standard、MPU、STM32F407VET6 和内部时钟，无外部引脚。[控制台](../examples/services/console.c) 在内存中执行 Shell 命令，[传感器](../examples/services/sensor.c) 提供模拟数据、处理命令并喂软件看门狗。可按自检编号定位第一处失败。`sensor stall` 和 `sensor feed` 用于这个模板的故障注入。
- [bus](../examples/bus/system.toml) 使用 Standard，未启用 MPU。三个应用演示直连、主题分发、拥塞、样本过期和请求应答。这个例子能核对路由行为，隔离性另行验证。
- [protected_records](../examples/protected_records/README.md) 演示 Protected 下 C 与 Rust 传递同一版定长记录，包含一次故意触发的 UsageFault。先读该例的测试条件和预期故障数。

## 连接控制台

### 保留仿真用的轮询接收

C 和 Rust 模板都能通过 QEMU 的 USART2 后端交互。下列脚本读取默认目录的**普通固件**，每隔约 25 ms 输入一个字节，逐项核对答复。`ss test examples/rust_console` 则运行直接调用 SDK 的自检分支。这两种结果均不能给出物理串口的吞吐量或丢字节率。

```powershell
ss build examples/shell
python tests/simulation/uart_shell.py
ss build examples/rust_console
python tests/simulation/uart_shell.py --rust
ss test examples/rust_console
ss verify examples/rust_console --simulation
```

### 在匹配的硬件上使用接收中断

[参考配置](../examples/shell/hardware.toml) 为 **STM32F407VGT6、1 MiB Flash、HSI 16 MHz、USART2、PA2 TX、PA3 RX、IRQ 38、115200 8N1**。F407VET6 的标称 Flash 容量不同。移植时核对芯片、引脚复用、时钟、串口电平、外接负载和全部内存分区，重新生成匹配的工程。

默认轮询线程在空读后睡眠 1 tick。按模板的 1 kHz 节拍，115200 8N1 在 1 ms 内可传约 11 个字节。一次粘贴一整行可能丢字节。连续输入优先在新目录生成带接收中断的工程。

```powershell
python scripts/console-rx.py .\target\ConsoleIRQ
ss build .\target\ConsoleIRQ
ss verify .\target\ConsoleIRQ
python scripts/console-rx.py .\target\RustIRQ --rust
ss build .\target\RustIRQ
ss verify .\target\RustIRQ
```

[生成脚本](../scripts/console-rx.py) 仅对指定参考模板操作，拒绝已有目录。它调用 `ss new`、`editor`、`draft`、`save`、`validate`，新增的配置只有 `hardware.toml` 中 USART2 的 `rx_irq = 1`，不烧录。已有匹配工程可直接修改对应设备的这一行，保留控制台独占读写授权。

```toml
settings = { init = 1, baud = 115200, rx_irq = 1 }
```

- 中断接收使用 [64 字节 FIFO](../driver/src/uart.rs)，读单字节的 API 不变。普通构建会启用对应的接收后端。这个设置在 CPU 代理运行 `ss test` 时应报 `SS512`。测试代理请保留原模板。
- 看到 `ss> ` 再送一行。等待答复期间也可能进字节，缓冲区有限。避免连续发送多条命令，执行长操作时尤其要等待新提示符。详情见[分步外设接口](STEPPED_IO.md)。
- [C](../examples/shell/console.c) 和 [Rust](../examples/rust_console/console.rs) 控制台用 CR 或 LF 结束一行，跳过空行，退格和 DEL 删除最后一个字节。输入使用 ASCII 可打印字符，最多 111 字节。非法字符或超长会丢弃整行。
- 读取返回 `SS_WOULD_BLOCK` 时保留已收到的前缀。FIFO 溢出或线路错误可能在交付前缀后才上报。遇到这类错误，控制台丢弃到下一处分隔符。若连分隔符也丢失，下一整行也可能被丢弃。先单发换行恢复同步，查询当前状态后再决定是否重试。协议没有端到端校验或操作者身份验证。

## 用命令观察和控制应用

按顺序尝试下表中的命令，每次等待提示符。两份串口模板的初始比例均为 2。

|命令|观察点|
|---|---|
|`help`、`sys info`、`sys uptime`|当前编入的命令、工程名、运行和空闲节拍|
|`sensor status`、`sensor scale 8`、`sensor status`|依次返回 `value=2`、`value=8`、`value=8`|
|`sensor scale 11`、`sensor scale 0x8`|数值越界或非十进制，均应失败，比例仍为 8|
|`app pause sensor`、`app list`|收到 `accepted` 后检查 `Paused`。发送 `sensor status` 会收到 `wrong state`|
|`app resume sensor`、`sensor status`|恢复运行后比例仍为 8|
|`app stop sensor`、`app list`、`app start sensor`|先确认 `Stopped` 再启动，回到 `Running`，代次递增，比例恢复为 2|
|`app restart sensor`、`app list`|再次检查代次、阶段、累计故障和控制权限|
|`app stop console`|控制台不能请求停止自己，返回 `denied`|

`accepted` 表示已提交。使用 `app list` 或被授权的 `ss_app_status` 复查阶段和代次，再发送下一条有依赖的操作。阶段不允许时返回 `SS_STATE`，已有管理请求时可返回 `SS_BUSY`。

[生命周期](../app/src/lib.rs)以整个应用为单位。暂停适用于 Running，恢复适用于 Paused。暂停保留线程和资源，受监控应用的软件看门狗停止倒计时，但系统节拍仍走，周期工作可能积压，命令票据仍会过期。停止或重启可从 Running、Paused、Faulted 请求，启动仅适用于 Stopped。清理时作废关联命令、工作槽和有关端口状态，复位本应用参数。重新初始化会重置该应用的软件看门狗。日志和跟踪仍可能留有旧代次的信息。重启无法撤回已经完成的外设动作。

### 先明确权限

[system.toml](../examples/shell/system.toml) 中的配置分别控制以下能力。

|目的|所需配置或条件|
|---|---|
|使用 Shell 的系统查询、日志级别和跟踪控制|`[services]` 中 `shell = "console"` 指定控制台应用，按需另开日志和跟踪|
|允许控制台暂停、恢复、启停或重启 sensor|控制台声明 `supervises = ["sensor"]`，目标 sensor 同时声明 `shell_control = true`。控制台直接调用应用控制 API 也受此限制|
|注册带 `admin = true` 的自定义命令|`shell_admin = true`，且控制台监督处理该命令的应用。注册普通命令无须这两项管理授权|
|读取故障记录|仅自身和有监督权的目标，列表会略过无权读取的记录|

`shell_admin` 是构建时对管理命令注册的约束。关闭它之前应移除相应管理命令。要同时禁止内置应用控制，还需关闭目标的 `shell_control` 并按需移除监督关系。`SS328` 提示服务配置或监督关系不符合要求，`SS321` 可提示自定义命令缺少授权。串口模板只适合可信本地调试环境。任何注册的处理函数仍须检查自己的输入和副作用。

## 添加应用命令

以 [sensor.c](../examples/shell/sensor.c) 中现有的 `sensor scale 8` 为例。下面是模板已有的配置片段，添加新命令时换用唯一的命令名和处理函数。

```toml
[[commands]]
app = "sensor"
command = "scale"
handler = "Sensor_SetScale"
argument = "u32"
help = "Set scale from 1 to 10"
admin = true
```

1. 在 `[services]` 的 `parameters` 中声明参数名、所有者、闭区间和初始值。`scale` 归 sensor 所有，取值 1 到 10，初值 2。参数只允许所属应用通过 `ss_service_parameter_get` 和 `ss_service_parameter_set` 访问。
2. 在目标应用实现 `SsResult Sensor_SetScale(uint32_t argument, uint32_t *value)`。无参数命令省略 TOML 的 `argument`，保持相同函数签名。先检查和设置参数，成功后写回值。
3. 在 sensor 线程中定期调用生成的 `ss_service_sensor_dispatch_try()`。它领取请求、调用本应用的函数、提交状态和值。生成文件位于 `.ss/build/app_1/ss_dispatch.c`，索引取决于应用顺序。处理过程占用目标应用的时间和权限。
4. 重新生成固件，测试正常值、上下边界、非法输入和重启后的初值。没有运行中的处理线程就收不到正常回复。示例控制台的同步调用可能睡眠，不在中断上下文调用。

C 可在控制台线程内用 `ss_service_shell_execute("sensor status", out, sizeof(out))`，这里 `out` 是字符数组。Rust 使用 `ss::service::shell_execute(c"sensor status", &mut out)`，结果借用输出缓冲区。两份串口模板都为输出预留 2048 字节并配置 8192 字节控制台栈。命令最多三词，参数限十进制 `u32`。输出空间不足可返回 `SS_OVERFLOW`，操作此时可能已经产生效果。

异步接口使用同一个[命令信箱](../service/src/command.rs)。全系统只允许一条在途命令。控制台调用 `ss_service_command_submit_try` 取票，按票据调用 `ss_service_command_collect_try`。`SS_WOULD_BLOCK` 表示尚无答复，`SS_OK` 后还需检查 `SsResponse.status`。当前响应未收走也会占用信箱。票据超时或相关应用清理后，旧回复会被拒绝。同步 Shell 每轮等待 1 tick，等待上限 `SS_COMMAND_TTL` 取 `tick_hz` 和 `2 × frame_ticks + 1` 的较大值，再截到 2147483647 tick。遇到 `SS_TIMEOUT` 或 `SS_CANCELLED` 先查询结果，避免重复执行。

## 查看本地总线

`comm list` 列出应用内 IPC 对象。`bus list` 列出应用间连接和本地主题。这里的总线通过静态路由传递数据，外部 CAN、I²C、SPI 等设备另见[设备权限](DEVICE_PERMISSIONS.md)。

从 [BusDemo 的配置](../examples/bus/system.toml) 追踪一条实际连接。发送方的 `sample` 是 Output，接收方的 `stream` 是 Input，两端都是 `u32`，并在 `accepts` 中允许 Queue。一个输入只允许一个写者。直连时 `from` 直接使用 `"publisher.sample"`。

```toml
[[topics]]
name = "readings"
source = "publisher.sample"

[[connections]]
from = "@readings"
to = "worker.stream"
channel = "Queue"
capacity = 2
```

- [发布者](../examples/bus/publisher.c) 通过 `ss_app_port_write` 顺序写入 12、30。送达位图按 `[[connections]]` 顺序从低位编号。首写 `delivered = 7`，三路成功。第二次 archive 容量为 1 的队列仍满，返回 `SS_PARTIAL`、`delivered = 3`、`failed = 4` 和 `first_error = SS_FULL`。盲目整批重发会重复投递已成功的目的端。
- [接收者](../examples/bus/worker.c) 从 Queue 依次取走 12、30。State 只保留最新的 30，读取不会消费。`shared = true` 表示通过内核控制的 State 共享快照，应用使用端口 API 读取。超过 `max_age_ticks = 20` 后先返回 `SS_EXPIRED`，随后为空。
- 单个 Rpc 路由只允许一笔在途调用。处理者按请求序号回复 42，错误序号或重复回复返回 `SS_STALE`。Stream 逐字节传 `u8`，Event 按位合并非零 `u32`。
- `bus status` 给出各路发布、读取、丢失和失效计数。满队列拒绝写入时仍要看本次返回码及位图，`lost` 不能涵盖所有拒绝。
- 自定义记录可用 `ss_app_port_write_bytes` 和 `ss_app_port_read_bytes_try`。两端的数据类型、字节数和版本必须一致。单条 1 到 512 字节，单次发布宽度乘目的端数不超过 1024。字段布局、端序和单位由协议双方约定，见[定长端口](RECORD_PORTS.md)。

## 调试时读哪些数据

|入口|数据和适用范围|
|---|---|
|`thread list`、`thread stack`、`thread budget`|线程状态、优先级、切换、采样节拍、栈大小、保存上下文时观察到的峰值、线程与应用剩余预算、耗尽和错过次数。`off` 表示相应预算未开启。采样峰值可能漏掉瞬时栈深，节拍统计不能据以宣称 WCET|
|`device list`|列出配置设备及其初始化开关。外部器件是否响应需要另测|
|`fault list`、`fault show 0`|启用 MPU 后可查可见故障，年龄 0 到 7，0 最新。详情含代次、PC、SP、状态和地址。用同一次构建的 ELF 定位代码|
|`work status sensor`|按应用显示工作槽、已用、就绪、周期和事件任务数。查询不领取工作|
|`log level 3`、`log status sensor`、`log show sensor`|每应用保留 8 条，满后覆盖最旧。记录等级 1 到 5，控制台为各应用设置统一阈值，0 静默。被过滤的写入也可返回成功|
|`trace start`、`trace stop`、`trace status`、`trace show`|默认关闭。全局保留 32 条线程切换，Shell 最多显示最近 8 条|
|`watchdog status`、`watchdog status sensor`|告警掩码、监控状态、周期和剩余节拍。软件告警锁存，迟到喂狗返回 `SS_EXPIRED`，不自动复位芯片|
|`fs ls`、`fs cat welcome.txt`|读取构建时嵌入的只读文本，最多 16 项，每项内容最多 512 字节。文件名 1 到 31 字节，仅 ASCII 字母、数字、点、下划线和连字符，不能以点开头|

`work_queue` 为每应用配置 0 到 16 槽。调用 `ss_service_work_submit(key, delay, period, filter)` 登记工作，应用需主动调用 `ss_service_work_take_try` 并处理结果。重复键返回 `SS_BUSY`，满返回 `SS_FULL`，无工作返回 `SS_EMPTY`。周期积压通过 `releases` 合并。事件掩码非零时延迟和周期都须为零，匹配的信号按位合并，领取后仍保留登记，`ss_service_work_cancel` 按键取消。

服务调用的字段定义和错误码见 [API](API.md)。[服务实现](../service/src)负责固定容量的数据结构，[ARM 入口](../arch/arm/services.rs)根据当前线程检查调用者和输出区域，[Shell 解析](../sdk/c/src/ss_shell.c)在控制台应用内完成。Standard Rust 应用可按需声明 `libraries` 中的 `fat`、`udp`、`update`。[扩展库](../service/extensions/src)分别需要应用提供块设备、完整 IP 数据报或暂存映像。UDP 传输和更新写 Flash 仍需集成方实现。Protected 配置这些扩展会收到 `SS329`。

### 没有串口时查看快照

```powershell
ss new .\target\Watch observer
ss test .\target\Watch
ss verify .\target\Watch --simulation
ss-verify .\target\Watch simulation --snapshot .\target\Watch\.ss\simulation\inspection.bin
ss build .\target\Watch
ss inspect .\target\Watch --adapter cmsis-dap
```

最后一条只预演。快照需由控制台线程主动调用 `ss_service_debug_publish()` 或 `ss::service::debug_publish()`。可查看发布时的状态，不能经此接口发送控制命令。连续读取同一序号无法确认系统还在前进。`debug_snapshot = true` 限 Standard、F407/G474/H743、MPU、主 SRAM、关闭 D-cache、最多 8 个静态应用和 16 个线程。错误组合报 `SS335`。接线前阅读[在线查看说明](INSPECTION.md)。

## 复现开发检查

在源码树运行。主机收行测试需要 GCC、gcc-ar 和兼容的 Rust GNU 主机工具链。

```powershell
python tests/host/service_policy.py
python tests/host/console_rx.py
python tests/host/console_rx.py --build
```

- [权限草稿检查](../tests/host/service_policy.py) 枚举监督关系、目标授权、管理命令开关、管理命令注册共 16 种组合，预期 8 种通过、8 种被拒绝。它检查构建配置，不执行应用。
- [收行检查](../tests/host/console_rx.py) 把相同的字节和错误送给真实 C、Rust 示例的收行循环，用主机替身记录送入命令解析器的行。重点检查溢出前的 `sensor scale 1` 和溢出后的 `0` 不会拼成 `sensor scale 10`。另查空读、线路错误、非法字符、退格、超长和下一行恢复。`--build` 包含上述收行检查，并构建两份 IRQ 工程、核对编译特性和制品。只需运行其中一种方式。
- 实板验收另记目标、接线、时钟、镜像、波特率、主机发送间隔和串口原始记录。可先按提示符逐行发送 `sensor status` 和 `sys info`，核对答复，再单独检查长行拒绝和恢复。未观察到驱动实际报告溢出时，不能把长行测试计为硬件 FIFO 溢出覆盖。已有的[系统服务验收记录](SERVICES.md)保留各自的版本与适用条件。

## 给服务选择执行位置

在 [multiboard_demo](../examples/multiboard_demo/README.md) 中，采样端调用库函数投递消息，内核只负责现有端口，记录端在自己的分区执行存储逻辑。三个角色独立选择。系统不会为一个库自动增加线程。应用是权限、预算和恢复的边界，同一应用的多个线程共享应用资源，分别受自己的调度约束。

| 位置 | 适用功能 | 谁分配资源 |
| --- | --- | --- |
| 调用者上下文 | C 诊断与文件操作、Shell 解析和已注册的命令处理、Standard 的 FAT、UDP、更新检查 | 调用应用负责栈、状态、执行时间及设备授权 |
| 内核机制 | Bus、Work、看门狗、运行状态、受控暂停与恢复、原有 Log、Trace | 构建期配置固定容量，沿用端口、超时和调度语义 |
| 独立应用 | Storage 所有者、后台 Logger、Supervisor、Console | 在 `apps` 中显式定义线程、时间窗及权限，存储和记录可合并 |

`ss generate` 输出 `.ss/generated/services.json` 和参与方的 `app_N/ss_services.h`，构建后的同名报告位于 `.ss/build`。报告列出执行位置、所有者、队列、有效线程类别、预算和所选扩展。修改配置需要重新生成。身份和编译输入纳入构建核查。MPU 下 C 支持库在各参与应用独立链接，平坦 Standard 共用只读代码，状态都由调用者管理。未选择的新功能不编译对应对象。具名存储实例的 C 和 Rust 应用可以直接使用[存储接口](STORAGE.md)。上述兼容单实例配置的应用也可以直接使用定长记录端口。

可给应用及其线程设置 `rt_class`，值为 `HardRt`、`SoftRt` 或 `BestEffort`。线程覆盖所属应用。类别不改变优先级、抢占规则、窗口或计费算法。Protected 仅在有效类别为 BestEffort 时允许省略 `deadline_ticks`。仍须声明有限的线程及应用预算、补充周期、应用时间窗和资源。此时 Lean 配置检查核对零截止期与两级预算，调度报告无该任务的完成承诺。显式填入的截止期仍按原语义监测。未标注、SoftRt、HardRt 在 Protected 下仍需正的截止期。仅标 HardRt 不会生成 WCET 或整机时限保证。

## 异步文件服务

新项目从[双实例模板](../examples/dual_storage/README.md)开始，按[存储指南](STORAGE.md)配置具名所有者、分步介质和日志路由。以下为兼容单实例接口，不能与 `[[services.storage_instances]]` 同时声明。

```toml
[services.storage]
owner = "recorder"
backend = "Ram"
timeout_ticks = 100
clients = [
  { app = "sampler", request = "sampler.request", response = "recorder.response", write = true }
]
```

每个客户端各自占有一对直连队列，`request` 和 `response` 均填写输出端全名。复制[完整配置](../examples/multiboard_demo/system.toml)中的两个端点和连接。两端类型分别为 `StorageRequest` 和 `StorageResponse`，均为 64 字节、版本 1、仅 Queue，容量非零，溢出策略为 `reject`，`max_age_ticks` 等于服务超时。不能复用主题或旁路分发。服务端通过本地输入端口识别对端，按生成的 `SS_STORAGE_SERVER_应用名_INIT` 执行写权限检查。消息不携带可指定调用者身份的字段。手工填写服务端权限常量或改写设备所有者程序都会改变可信假设，应重新检查服务端代码。

- `Ram` 使用所有者提供的定长文件数组。`Rom` 只允许读。调用 `ss_service_storage_memory` 可访问编号、偏移和长度满足边界的 RAM 或固件常量区。该接口不提供目录、分配器或断电事务。
- `Device` 加 `device = "archive"` 时，以 `hardware.toml` 的逻辑绑定解析实际控制器。该控制器所有授权范围都必须属于同一所有者且 `exclusive = true`，禁止 HAL 重复占用。设备必须支持所需操作，本节兼容配置下，QUADSPI 识别和旧 SD 读接口均禁止写入。Protected 原生存储使用 [`[[services.storage_instances]]`](STORAGE.md)，单独声明读写范围与设备写能力。应用仍须提供具体设备的有界回调、文件范围和错误处理。磁盘管理、文件级 ACL 和持久化取决于这个所有者。Standard 平坦镜像对违规直接 MMIO 没有物理隔离保证。
- 每条链路由单个线程独占客户端状态和相应服务端状态。调用 `ss_service_storage_open` 后至少等一个新 tick 再提交，避免重启后同一票号与同一时间戳重合。一个客户端同一时刻只保留一个请求，票号溢出需要重新打开。文件读写每次 1 至 32 字节，不传递跨应用地址。
- `submit_try` 返回 OK 表示排队成功。满、未到启动时间、已有在途请求分别返回 FULL、WAIT、BUSY。`collect_try` 只在 OK 时交付数据，WAIT 和 STALE 保持等待。后台 `serve_try` 每次处理一项，或仅重发先前完成的应答。返回 OK 表示应答已送出，具体读写结果由客户端取得。回包队列满会保留一项结果，超时丢弃，绝不重做已完成的写操作。应用可按轮询或已有端口等待机制组织运行。
- 到达超时值即不再接受结果。使用 32 位模差计算，要求在途状态至少每半个计数周期被检查一次，长时间停机需重新打开。硬件动作可能已开始或完成。超时、暂停、服务重启及掉电均不保证撤销写入。持久设备应在所有者内实现幂等、取消和介质一致性策略。回调不得无限等待或保存调用栈指针。使用调用者自己的预算检查最坏情况。

接口见 [ss_storage.h](../sdk/c/include/ss_storage.h)。应用开发者可独立替换存储端。对权限和设备的承诺只覆盖经过检查的控制器与接口。

## 记录背压与故障隔离

`services.diagnostic_streams` 每项通过 `source` 和 `kind` 绑定一个专用队列。Log、Binary、Fault 的端点类型依次为 `LogRecord`、`BinaryRecord`、`FaultRecord`。同样采用 64 字节、版本 1、仅 Queue 和 `reject` 策略。每条消息最多含 48 个原始字节，可含零。普通日志写满不会占用故障或二进制队列的空间。合成 Fault 流不代替处理器异常现场缓存。所有队列共用处理器和接收方应用时仍有调度干扰。

[诊断接口](../sdk/c/include/ss_diagnostics.h)每次提交只调用一次非阻塞发送。每个生产线程为每个流维护独立的饱和计数器，记录成功投递、满丢弃与其他拒绝。由消费端选择 RAM、UART、USB、RTT 或物理文件等输出。此例消费到 RAM，未内置通用 RTT、USB 磁盘、TF 写卡或 NOR 持久化适配。已有控制台 Log 的覆盖最旧策略保持不变。

```powershell
python tests/host/service_io.py --integration
python tests/acceptance/demos_live.py
```

主机用固定容量替身测回绕、拥塞、重启旧票、非法长度与权限，再以 QEMU 核对 Standard、Protected 的真实端口及禁用裁剪。第二项重放三板 SWD 观察。[真实 TF 卡和板载 NOR](../tests/alpha/FIELD30.md)另有实测。写入仅覆盖指定扇区。掉电一致性、长期耐久和带文件系统的实卡服务仍须另行验证。

### FatFs 和 littlefs 文件系统

[存储端适配器及可生成工程](../community/storage/README.md)复用相同请求应答和单所有者接口。示例在 F407 Standard 内部 RAM 上分别运行 FatFs 和 littlefs，读之前卸载再挂载。每条链接使用所有者分配的文件号范围。物理卷在 I/O 或同步故障后拒绝跨链接继续访问。H743 的[两扇区台架](../tests/hardware/README.md#h743-两扇区-littlefs)另行确认了实际 NOR 的格式化、创建、复位后只读挂载和清理。真实 TF 卡、任意布局、断电恢复和阻塞上界尚待验证。无需文件系统的项目继续使用只读 ROM 或 RAM 回调。
