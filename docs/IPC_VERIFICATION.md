# 应用内通信的数学模型与实现检查

## 证据范围

|对象|Lean 4 中的性质|运行时及独立复核|
|---|---|---|
|所有静态对象|应用区间、编号上限、容量与参数范围|按 TOML 顺序重算全局对象编号，逐项比较 ELF 描述符|
|流和消息|跨尾部的两段访问不相交，部分读写不越界，长度头往返，短读可重试|独立 FIFO 对照，1 到 509 B 容量抽样，C/Rust 及 MPU 仿真|
|等待集|第 k 位等于成员 k 的可读谓词，最多 32 位，成员索引局部且去重|重建成员表，检查直接交接、事件消费、多等待者、跨应用拒绝和位 31|
|[事件链](EVENTS.md)|有序性、一次遍历得到唯一解、无新发布不触发、掩码和路径长度|双域同名事件、255 跳路径、重排连接拒绝、最高位触发、消费顺序|
|块池|代数单调、不复活、单拥有者、同接收者 FIFO、撤销保持顺序、容量与内存区间|主机测试、链接符号与基址表复算、静态与动态线程回收、应用和作业重启|

数学模型假定一次成功操作不可分割，失败不改变持有状态。内核在单核 Cortex-M 的监督调用期间屏蔽可屏蔽中断。未形式化证明编译器、异常入口、DMA、原生指针和应用对生命周期约束的遵守情况。此处没有给出任何路径的 WCET。

## 块的状态与时间顺序

[SSBlocks.lean](../proof/SSBlocks.lean) 将槽的阶段划分为空闲、线程持有和等待指定线程领取。每次取得或转交时推进 64 位代数，领取和归还时保持代数。两个 32 位字在一次临界区中完整读写，不能拆成两次用户过程。

定义状态序号为 `3 × 代数 + 阶段值`，其中排队为 0、持有为 1、空闲为 2。每个改变槽状态的步骤都使序号严格增大。其他槽的步骤对本槽没有效果。`leaseOldTokenNeverReturns` 据此证明当前凭证经历一次变化和任意后续有限步骤后，都不能再以原代数取得访问权。`leaseWordEncoding` 与 `leaseWordCarry` 校验两个字的表示及进位，`leaseRetired` 表明达到最大代数且处于空闲时不会重新分配。

`leaseCoherent` 要求队列没有重复槽号，而且每个在队元素恰好对应一个有效的排队槽。从空队列开始，`leaseTransferSafe` 证明投递时有剩余空间且仍然一致。`leaseReceiveSafe` 证明领取只改变选中的槽，`leaseRevokeSafe` 证明删去需要撤销的槽不会破坏其余交付。`leaseSlotBound` 和 `leaseSlotSeparation` 要求池的总区间已分配，索引处于有效范围。代码对应 [BlockLedger](../comm/src/leases.rs) 和 [Cortex-M 块池入口](../arch/arm/blocks.rs)。

## 字节与等待集

[SSBuffers.lean](../proof/SSBuffers.lean) 分开建模环形范围和逻辑字节列表，`frameReadExact` 证明读取头部消息后完全保留后续字节。`frameRetry` 证明短读报告所需字节数且保留完整队列。`waitMaskBit` 和 `waitMaskFitsWord` 证明顺序与表示宽度。具体可读条件由运行时的 `ready` 计算，模型接受这个谓词作为输入。模型未证明环形数组与列表之间的精化关系，使用[独立对照测试](../comm/tests/rings.rs) 和[目标测试](../tests/host/byte_ipc.py) 补充检查。

## 重放

```powershell
. .\scripts\env.ps1
cargo build --locked -p ss-cli -p ss-verify
Push-Location proof
lake build
Pop-Location
python tests/host/block_ipc.py validation
python tests/host/byte_ipc.py
python tests/host/event_ipc.py
```

在带有 `Pool` 的工程中启用 `[build]` 下的 `lean = true` 会加入块池模型。包含 Stream、Message 或 WaitSet 的工程会加入字节模型。有事件链时加入 SSEvents 模型。配置证书检查输入的数值约束，验证器另行解析链接结果，检查载荷、符号位置、归属、描述符和等待集顺序。查看 `.ss/simulation/Evidence.lean`、`proof.json`、`lean.log` 及 `image.json` 可以区分两类证据。`ss verify 工程 --simulation` 会依据工程重新生成证明并调用 Lean，开发态 Protected 需另加 `--protected-dev`。
