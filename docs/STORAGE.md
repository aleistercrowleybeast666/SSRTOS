# 存储服务与多路记录

## 创建与划分

从 [dual_storage](../examples/dual_storage/README.md) 开始。`hardware.toml` 描述控制器、引脚、时钟与别名。`system.toml` 的每个 `[[services.storage_instances]]` 指向一个已声明的独立应用。一个物理控制器及其别名只交给一个所有者。若一个控制器连接多个介质，由这个应用按静态文件号或卷表复用控制器，不能分别交给不同分区。设备选择能力还取决于平台适配。旧的 `[services.storage]` 留作兼容，同一工程只能选一种声明。

每个所有者必须只有一个静态 SoftRt 线程，使用周期时钟、有界预算、MPU、权限检查和应用级恢复。每个工作线程在自己的时间窗内运行，不能调用无界阻塞接口，也不能跨分区持锁。非存储应用不得绕过所有者直接取得其控制器。`ss validate` 检查归属、别名、缓冲与端口，`ss build` 在最终链接时再检查栈、代码、数据段与实际 RAM 分区。内核不增加线程、全局锁或文件系统回调。各分区的服务状态、32 字节对齐的工作缓冲和队列相互独立。不同实例仍共享 CPU 与底层总线，集成方需为干扰预留时间。

## 调用和完成

* 每个客户有独立的一对 64 字节 v1 队列，满时拒绝。C 包含 `ss_services.h`，用 `SS_STORAGE_SAMPLES_CLIENT_INIT` 初始化 `SsStorageLink`，依次调用 `ss_service_storage_open`、`ss_service_storage_submit_try` 和 `ss_service_storage_collect_try`。Rust 在 `include!(env!("SS_APP_CONFIG"))` 后使用 `ss::storage::Client::open(STORAGE_SAMPLES_CLIENT)`、`submit_try`、`collect_try`。每次最多 32 B，一个队列对同一时刻只有一个请求。不得在关键线程等待回复。
* `WAIT` 或 `STALE` 时让出本次作业。`FULL` 表示提交没入队。`cancel_try` 只表示取消消息入队，等待 `CANCELLED` 才能确认。已完成的请求仍可能返回成功。超时仅表示调用方不再等待，可能已经写入。重复写入需要应用自己的幂等协议。票号耗尽拒绝复用，重新打开前须确认队列清空。重启后至少隔一 tick 才能提交。
* C 所有者使用 `ss_service_store_buffer` 和 `ss_service_store_advance_try`，Rust 用 `ss::storage::Backend` 和 `advance_try`。每次调用最多执行一次驱动步骤。所有者固定后端和上下文，回调只在本线程同步执行，禁止保存输入、输出或栈指针。`BEGIN` 发起，`POLL` 推进，未完成返回 `WAIT`。`ABORT` 只有在确认不会再访问设备缓冲时才能返回 `OK`。撤销不明必须隔离。服务端回复满只保留结果，不能再次操作介质。
* `OFFLINE`、`NO_SPACE`、`IO` 只可用于已静止的事务。无法判断时返回 `QUARANTINED`。应用内锁存只能保护本次应用生命周期，有物理在途事务的驱动还必须在特权端跨应用重启保持隔离。内存后端无物理在途事务。不得把一个 RAM 回调直接替换成阻塞式 HAL 循环。
* `Raw` 不链接文件系统。可选 `FatFs` / `LittleFs` 要求把 [适配器](../community/storage) 和经过审核的上游源码显式加入所有者。编译器检查选定的适配文件，具体介质函数、文件号、持久化语义和工作内存由集成方绑定。不能由文件名推断挂载成功、可预测延迟或抗掉电性。未配置实例时不编入新服务。

## 记录语义与恢复

`LogRecord`、`BinaryRecord`、`FaultRecord` 使用各自的 64 字节 v1 队列。发送端 `ss_service_diagnostics_submit_try` 使用独立计数器，接收侧 `ss_service_store_stats` 或 Rust `stats` 按文件号查询写入、过期、序号缺口、错误和部分完成计数。缺口不等于精确丢包数。每路独立设置队列容量、Reject 或 DropOldest、文件号和环形槽数。较小优先级数先选，相同优先级按配置顺序。持续高优先级流量可能使低优先级饥饿，应限制源速率。客户请求与记录交替获得发起机会，客户之间轮询。客户不能读写该实例保留的记录文件。

内核先把异常写入现有预分配故障环，线程按监督权读取 `ss_kernel_fault_read`，然后尝试将副本交给记录通道。内核不调用文件系统。示例仅导出最新可见的不同事件，故障风暴可能覆盖历史。每条记录分两次写入，只有两次均成功才计完成，第二次失败记部分完成。需要掉电原子性时应自行使用日志、校验和提交标志。默认环位置、计数器及 RAM 内容会随所有者重启重建。真实介质应先扫描有效记录或恢复检查点，再允许覆盖。
