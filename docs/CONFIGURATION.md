# 两份配置文件

[hardware.toml](../examples/minimal/hardware.toml) 标识参考芯片、封装、板、复位频率及可分配内存。pins 将引脚映射到功能，devices 描述具体设备，IRQ 使用外部中断编号，不能重复占用。

[system.toml](../examples/minimal/system.toml) 描述两种模式、构建选项、静态应用、端口、服务和时序。统一 version = 1，未知字段、负容量和单位类型错误均拒绝。字段后缀 _bytes、_hz、_ticks 分别表示字节、赫兹和系统 tick。优先级 0 最高，31 最低。省略应用 threads 时自动生成 `应用名_main`，优先级 16，栈 1024 字节。

Schema 由 Rust 类型导出，使用 `cargo run -p ss-config --bin ss-schema` 再生。JSON Schema 用于形状与提示，跨表规则由同一 Rust 校验器完成。资源的数学约束不应仅依靠前端控件。

端点用 `应用.端口`，主题引用用 `@主题`。一个输入只允许一个生产者。State 和 Event 容量为 1。窗口按开始时间升序，无重叠，允许空隙。每项预算必须配套补充周期，0/0 代表在 Standard 中关闭。

## 应用资源

参考 [应用内通信](../tests/simulation/ipc/system.toml) 及 [动态资源](../tests/simulation/dynamic/system.toml)。IPC 类型为 Semaphore、Mutex、Queue、Event。动态配置仅 Standard 可用。总额度至少覆盖 heap_bytes、stack_bytes、每个分配槽 24 B、每个对象槽 96 B 和每个动态线程 128 B。槽的估算是保守的额度检查，最终开销以实际 ELF 为准。线程栈均分，8 字节对齐。allocations 限制同时存活的私有堆分配次数。entries 是应用自己的候选入口。

## 服务与命令

可运行配置见 [examples/shell](../examples/shell/system.toml)。在 [services] 下用 shell 指定控制台应用。它的 supervises 必须列出可控目标，目标还须有 shell_control = true。此限制同时应用到直接生命周期 SVC。只授予监督权可查看故障而不能通过控制台重启目标。shell_admin 是构建期许可，不能代替终端身份验证。连接 UART 的人可使用编入该固件的全部命令。现场发布时应关闭开发控制台或另做接入控制。

每项 [[commands]] 填写 app、command、handler、help。可选 argument = "u32" 和 admin = true。命令为两个词，例如 sensor scale 后跟十进制参数。命令必须由独立应用处理，处理函数签名见 [sensor.c](../examples/shell/sensor.c)。从该应用线程调用生成的 dispatch_try。命令等待上限为一秒或两帧加一 tick 中较大者，最多 INT32_MAX tick。控制台栈需容纳调用者缓冲和解析器，示例保留 8 KiB。

work_queue 为每应用槽数 0..16。watchdog_ticks 和 watchdog_apps 配合使用，启用时要求固定 tick。parameters 最多 32 项，owner 决定读写权，minimum、maximum、initial 均为 u32。filesystem 只启用随控制台编入的只读文件集，files 最多 16 个文件，每个不超过 512 UTF-8 字节。log 和 trace 默认关闭。

Standard 的 Rust 应用可显式选择 libraries = ["fat", "udp", "update"] 的子集，生成器按应用用 Cargo.lock 独立编译 ss_extensions。未选功能不编入该库。Protected 拒绝这些尚未审定的第三方服务。静态 Shell 和内核服务在开发映像中仍然属于待审查代码。
