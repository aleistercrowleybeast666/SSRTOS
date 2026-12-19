# 两份配置文件

[hardware.toml](../examples/minimal/hardware.toml) 标识参考芯片、封装、板、复位频率及可分配内存。pins 将引脚映射到功能，devices 描述具体设备，IRQ 使用外部中断编号，不能重复占用。

[system.toml](../examples/minimal/system.toml) 描述两种模式、构建选项、静态应用、端口、服务和时序。统一 version = 1，未知字段、负容量和单位类型错误均拒绝。字段后缀 _bytes、_hz、_ticks 分别表示字节、赫兹和系统 tick。优先级 0 最高，31 最低。省略应用 threads 时自动生成 `应用名_main`，优先级 16，栈 1024 字节。

Schema 由 Rust 类型导出，使用 `cargo run -p ss-config --bin ss-schema` 再生。JSON Schema 用于形状与提示，跨表规则由同一 Rust 校验器完成。资源的数学约束不应仅依靠前端控件。

端点用 `应用.端口`，主题引用用 `@主题`。一个输入只允许一个生产者。State 和 Event 容量为 1。窗口按开始时间升序，无重叠，允许空隙。每项预算必须配套补充周期，0/0 代表在 Standard 中关闭。
