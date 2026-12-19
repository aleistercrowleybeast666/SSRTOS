# 事件链及汇总规则

[完整示例](../examples/events) · [运行时](../comm/src/events.rs) · [配置校验](../tools/config/src/events.rs) · [证明模型](../proof/SSEvents.lean)

## 给系统配置增加连接

在同一个应用的 `ipc` 列表中声明来源和目标。允许先写目标，名字区分大小写。

```toml
ipc = [
    {name="ready", kind="Event"},
    {name="position", kind="Event", links=[{target="ready", mask=1, bits=1}]},
    {name="velocity", kind="Event", links=[{target="ready", mask=1, bits=2}]}
]
```

C 线程调用 `ss_comm_event_post(SS_IPC_POSITION, 1u)`。另一个线程可通过 `ss_comm_event_wait(SS_IPC_READY, 3u, SS_COMM_EVENT_ALL | SS_COMM_EVENT_CONSUME, 20u)` 等待两路结果。Rust 写法为 `ss::comm::wait(IPC_READY, 3, true, true, 20)`。若要让两路齐备后自动触发其他事件，在 `ready` 上附加 `links = [{target="next", mask=3, bits=1, all=true}]` 并声明 `next`。

## 一次发布的边界

1. 记住已有事件位，将本次发布的位单独记录。普通的等待、清除及超时不传播。重复发布已经为 1 的位仍然可以传播。
2. 按拓扑顺序逐条访问连接。来源本次收到的位必须与 `mask` 相交。默认为任一位命中即可。`all=true` 还要求来源累计保留的位覆盖整个掩码。匹配时将 `bits` 按位或入目标，并计入目标本次收到的位。
3. 在同一个系统调用内处理全部直接等待者。按线程编号从小到大竞争，消费先于等待集快照。等待集观察剩余的可读位。直接消费不会使已经传播的下游事件失效。

事件组只记录状态。多次置位可能合并。应用要在一轮结束后清除需要重新收集的位。需要逐条历史时应配置消息队列。连接没有回调，不从中断递归调用用户函数，也不能跨应用。非特权应用仍须通过已有 SVC 入口。跨应用连接使用端口。

## 成本与复核

系统最多 256 个静态 IPC 对象、512 条事件连接。每条连接在只读表中占 12 B，启用任意连接后每个事件组多 4 B 内核暂存，未使用连接时移除。一次发布最坏扫描全部事件组、全部连接、直接等待者和订阅者。若 E 为事件数，L 为连接数，T 为线程数，K 为每个集合成员数，事件发布的扫描量为 O(E + L + T × (1 + K))，另计可读性查询、就绪队列维护和重调度。含池的等待集还需扫描块所有权记录。报告的最长路径是连接数，不能换算成最坏执行时间。

构建器按应用排序并拒绝重复、成环、不存在的目标、非事件及零掩码。静态初始化检查连接顺序。独立复核器直接分析固件中的 `ss_table_EVENT_LINKS`，按 TOML 重建本地编号和连接集合，并确认目标写入没有迟于该目标的出边读取。检查器接受合法的不同拓扑顺序。`image.json` 的应用记录含 `ipc_event_links` 和 `ipc_event_depth`。

[Lean 模型](../proof/SSEvents.lean) 中 `evSorted` 证明有序且严格前向的连接满足读写顺序。`evSnapshot` 与 `evUnique` 证明单次遍历计算出唯一的汇总结果。用最后各节点收到的位同时计算所有连接时，得到相同结果。`evNoSpontaneous` 排除没有新发布时旧状态自行触发。模型假定串行执行，不覆盖编译器和中断屏蔽实现。

```powershell
cargo test -p ss-comm --test events
python tests/host/event_ipc.py
python tests/host/communication_targets.py --example events
```

`event_ipc.py` 在独立工程内启用 Lean 并重放证书，重排七条合法连接中的首末条，要求 ELF、BIN 与 HEX 一致且仍被拒绝。另有分属两个 MPU 应用的同名对象、无等待集、反向声明 256 个事件、255 跳路径和 LTO 检查。
