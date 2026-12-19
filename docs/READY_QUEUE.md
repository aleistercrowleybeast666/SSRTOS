# 就绪队列的位图、选择顺序和检查次数

实现入口是 [CoreState::select_allowed](../kernel/src/scheduler.rs)，模型在 [SSReady.lean](../proof/SSReady.lean)。
从轮转**之后**的队列开始计算。设 `n` 为该镜像预留的线程槽总数，包含 Standard 的动态线程上限。
静态线程数相同但动态配额不同的工程，需要各自的界。

## 一次选择

1. `x` 是 32 位无符号就绪位图。低位对应更高优先级。`rqFirst` 给出最低置位的规格，`rqClear` 使用与内核相同的 32 位 `x & (x - 1)`。`rqPeel` 证明非零时只消去选中的位，`rqAllLevels` 证明 32 步足够，结果严格递增且恰好覆盖全部置位。零字不调用硬件的计数指令。
2. `RqShape` 假定 `n ≤ 32`，各有效优先级的链表长度至多 `n`，成员编号落在 `[0,n)`，队列非空与该位为 1 等价。`rqUpdateShape` 检查改写单列时的位图一致性。`rqIdle`、`rqPriorityAndFifo` 证明没有符合掩码的就绪线程才会返回空，候选来自最高可用优先级，且在该列按 FIFO 取第一个符合资格的线程。
3. 候选和最终执行者要分开看。若上一线程仍就绪、受掩码允许、没有请求轮转，且候选优先级数值不小于 `min(上一线程阈值, 上一线程优先级)`，它继续运行。`rqDispatch` 等定理约束保留与抢占的结果。已经失去时间窗或预算的线程需由调用方清掉资格位。
4. 再假定非空列展开后线程编号不重复，`rqLinearCost` 证明一次选择至多进入 `n` 个非空优先级队列，至多检查 `n` 个线程。两个计数分别受限，没有把这两个循环相乘。

## 把证明带入一次构建

启用 `[build] lean = true`，执行 `ss build`、`ss verify`、`ss report --json`。`data.lean.ready_queue` 中的 `thread_slots`、`priority_visits_at_most`、`thread_tests_at_most` 应一致。配置定理 `SS.cfgReadyCost` 把工程的 `n` 代入

```text
fixed + levels × perLevel + threads × perThread ≤ fixed + n × (perLevel + perThread)
```

若要将右侧解释为周期，必须另外保证各项是正确的周期上界。每列的费用需要覆盖寻找最低位、读取队头以及可能的空指针判断。固定项需要覆盖轮转、位图终止判断、阈值处理与尾部更新。这个公式不提供这些输入，也不包括构造资格掩码、异常进出、MPU 更新及其他系统负载。参见[实时预算](REALTIME.md)。

## 复现及边界

```powershell
. ./scripts/env.ps1
cargo test --locked -p ss-kernel --test ready_word
python tests/performance/ready_report.py --check
python tests/host/ready_dynamic.py
```

* 33 条模型定理逐项审计公理依赖。配置定理另计。测试使用 Lean 的可执行定义，与内核比较 64 × 64 个确定性状态，覆盖全部 32 个编号。4,096 次结果一致，包含 1,215 次空闲、48 次阈值改变候选、5 次所有优先级都非空。分类可重叠。[记录](../tests/performance/results/ready-grid.json)绑定源码摘要和 12 个反向对照。
* Rust 测试另做 150,000 步状态变化，用独立的优先级和入队顺序参考选择器逐步比较。动态工程还检查构建开关关闭后不会显示上轮证据。
* 以上没有机械证明 Rust 链表的 `head/next` 与 Lean 列表对应，没有证明编译器把 `trailing_zeros` 正确翻译为机器指令，也未证明所有运行时操作都保持前提。计数不是 WCET。镜像与板级证据独立记录。
