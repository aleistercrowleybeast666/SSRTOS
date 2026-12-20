# 定长消息与单写多读快照

从[可运行的 C/Rust 工程](../examples/protected_records/README.md)开始。数据通过现有应用端口传递，发送代码只看到自己的端口号，直连和主题都在 `system.toml` 配置。没有连接到任何定长消息的工程不会编译这两条 SVC，也不分配记录区。

## 声明相同的线格式

在生产者应用中加入下面的端口。

```toml
ports = [
    { name = "sample", direction = "Output", data_type = "Telemetry", message_bytes = 64, schema_version = 3, accepts = ["Queue", "State"] }
]
```

在读取方的应用中声明输入。

```toml
ports = [
    { name = "feed", direction = "Input", data_type = "Telemetry", message_bytes = 64, schema_version = 3, accepts = ["Queue"] }
]
```

应用名分别为 `publisher` 和 `supervisor` 时，可以直接连接。

```toml
[[connections]]
from = "publisher.sample"
to = "supervisor.feed"
channel = "Queue"
capacity = 2
```

也可定义 `[[topics]]`，将 `name = "latest"` 和 `source = "publisher.sample"` 绑定，再用 `from = "@latest"` 连接到其他输入。每个输入只允许一个写者。两端都必须接受连接选择的通道。

- `data_type` 是大小写敏感的协议名称，使用字母开头的 1 到 48 个 ASCII 字母、数字或下划线。名称、长度和版本必须一致。字段顺序、单位、字节序或语义变化时，开发者应更改版本。构建器无法从同一名称推断两种业务结构体的语义是否相同。
- 自定义消息宽度为 1 到 512 字节，版本为 1 到 65535。一次发布的宽度乘总目的端数不得超过 1024 字节，直连、主题和共享读者均计入。上限限制单次复制工作量，不能直接换算成硬件执行时间上界。
- 旧的 `u32`、`u8`、`bytes4` 保持原有值接口，新字段省略或同时为零。`Stream` 逐字节传 `u8`，`Event` 和 `Rpc` 继续用 `u32`。需要在应用内传可变长帧时可用[应用内通信](IPC_VERIFICATION.md)。
- `State` 容量为 1，读不消费，后写覆盖前值。`Queue` 和自定义 `Buffer` 以一条完整记录为最小入队与出队单位。默认满时拒绝，`drop_oldest` 每次只淘汰一条完整记录。Protected 禁止阻塞式溢出策略。

## 发送和接收

C 包含 `ss_app.h`、`ss_config.h` 和自己的协议头。每个自定义端口都会生成 `SS_RECORD_BYTES_<端口>` 与 `SS_RECORD_VERSION_<端口>`。下面的变量都应放在调用线程的栈上。

```c
Telemetry frame = {0};
SsDelivery result = {0};
SsResult rc = ss_app_port_write_bytes(SS_PORT_SAMPLE, &frame, sizeof(frame), &result);
```

发送后可立即复用源缓冲区。`SS_PARTIAL` 表示部分接收者成功，检查 `result.delivered`、`result.failed` 和 `result.first_error`。位号按照连接声明从 0 开始。直接重发会让已经成功的队列收到重复消息。

```c
Telemetry sample;
SsRecordInfo info;
SsResult rc = ss_app_port_read_bytes_try(SS_PORT_FEED, &sample, sizeof(sample), &info);
```

Rust 接收使用 `ss::app::read_bytes(PORT_COPY, &mut data)`，发送使用 `ss::app::write_bytes(PORT_ECHO, &data)`。固定数组按 `RECORD_BYTES_COPY as usize` 定长。接收报告的 `timestamp()` 返回 64 位发布时刻，单位为 tick。需要等候时，先调用现有 `ss_app_port_wait` 或 `ss::app::wait`，唤醒后仍应检查读取结果。

| 检查 | 行为 |
|---|---|
| 缓冲区 | 两个跨度均须在当前活动线程栈中，互不重叠。报告地址对齐 4 字节。实际长度必须精确匹配。无权限、错误长度、越界和报告重叠均在消费前拒绝 |
| 版本和元数据 | 内核填写 `schema_version`、`sequence`、`generation` 和 `tick_low/tick_high`。每条连接各自编号，序号按 32 位回绕，重建后结合发布者代数区分 |
| 过期 | `max_age_ticks` 为零关闭时效检查，超过指定值返回 `SS_EXPIRED`。过期队首会被丢弃，过期快照失效。失败时不要读取旧输出 |
| 生命周期 | 停止任一端时，该端相关连接失效，等待者被取消。其他读者仍可读取自己的有效快照。暂停保留数据，时刻继续推进 |

[示例协议头](../examples/protected_records/records.h)用编译期断言核对总大小及字段偏移，[Rust 读者](../examples/protected_records/candidate.rs)逐字段按小端解码。不要传指针、未初始化的填充字节或未校验的外来枚举判别值。对跨端序、不同编译器或不同整数表示的工程，优先逐字段显式编码。

## 共享与开销

同源 `State` 的多条连接都指定 `shared = true` 时，生成器让它们共用内核静态区中的一个载荷体。各读者保留自己的序号、有效位、时效和统计。处理器在串行化的系统调用内完成检查与整条复制，不把共享地址映射给应用。没有开放可直接解引用的跨应用共享区、外设 DMA 写入或零复制协议。仅在 MPU 生效且未授权的写者无法访问该区域时，才可据此讨论空间隔离。

示例的定长载荷共 256 B，包含深度 2 的直连队列 128 B、两个共享读者的快照 64 B、回送队列 64 B。另有原端口游标、消息头和布局表。目标端在读写时使用不超过该工程最大消息宽度的异常栈暂存区。实际保留内存以 `image.json` 的 `ram.compiler_layout.port_fabric` 和链接结果为准。

## 复核

- [记录区单测](../app/tests/records.rs)覆盖边界长度、扇出、混合 ABI、满队列、回绕、时间戳、失效、别名和重启。[配置测试](../tools/config/tests/records.rs)检查类型与资源限制。
- [静态规划](../tools/config/src/records.rs)推导偏移量。[配置证明](../tools/cli/src/proof.rs)将宽度、版本、区间、容量以及复制预算转成 Lean 的具体算术命题。它依赖配置翻译正确，不能推导任意源代码或处理器时限。
- [ELF 检查器](../tools/verify/src/tables.rs)独立解析路由、实际记录表和 SVC 指令。[离线测试](../tests/host/record_ports.py)在临时副本中逐行改变偏移、长度和版本，同时重新生成 BIN 与 HEX，要求检查器拒绝。
