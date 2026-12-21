# 应用重建时的 RAM 覆盖检查

一次重启会丢弃旧线程上下文。暂停后继续运行则保留现场，两者的测试预期相反。此处只分析使用 MPU、栈静态分配、没有并发读写的单个应用。外设和 DMA 清理由[独立契约](DMA_MODEL.md)约束。

## 从输入到写入

1. [配置器](../tools/config/src/validate.rs)把应用 RAM 顶端向低地址逐栈分配。每个栈至少 512 B，长度是 32 B 的倍数，最下方至少留下 32 B。链接器的 data、BSS、池和对齐填充都应位于栈以下。独立检查器另核对最终表与链接段。
2. 启动时，[区域检查](../arch/arm/regions.rs)从每个应用的完整长度开始扣减。新栈必须紧贴上一个区间且位于同一应用。长度、guard 属性、顺序、别名和越界错误均阻止缩减可清零区间。[MPU 初始化](../arch/arm/mpu.rs)检查数据与 BSS 结束处没有越过这个边界。
3. [重建](../arch/arm/apps.rs)在 MSP 上重置资源、核对在途风险、清除整个低地址前缀，再按镜像恢复数据。线程栈从只读表取址，逐一填充并创建初始帧。每个栈底 32 B 在该线程运行时作为保护区。全部建好才允许调度。
4. [Cortex-M 实现](../arch/arm/runtime.rs)在 MPU 分支检查目标地址的字对齐、长度的 32 B 粒度和地址加法。若无效，停止于 `0x605`。[块循环](../arch/arm/entry.S)每次执行两次 STMIA，各写 4 个字，零块直接返回。非空调用额外占用 8 B MSP 保存 R4、R5。没有堆分配、设备等待、解屏蔽或应用回调。前缀加各栈的块数等于 RAM 字节数除以 32。此工作量随分区大小增长，不是常数时间。

## 证据对应关系

| 层次 | 检查内容 | 结论限制 |
| --- | --- | --- |
| [Lean 模型](../tests/acceptance/SSRam.lean) | `reserveSpec` 规范一次接受的栈。`blockExact` 检查两个 16 B 子区间的覆盖。`wholeRam` 对任意长度的成功栈序列归纳。`noOldByte` 与 `untouchedOutside` 给出区内恰好一次、区外零次的覆盖 | 仅数清零和重画基础步骤。恢复初值、BSS、守卫及初始帧还会进行后续写入。自然数偏移，假定合法且无地址回绕的区域 |
| [Rust 探针](../tests/acceptance/ram_model.rs)和[对照脚本](../tests/acceptance/ram_model.py) | 两种 MPU 属性各 12,674 步，含 1,410 次接受和 11,264 次拒绝。检查返回与剩余长度，变更六列均触发拒绝。见[记录](../tests/acceptance/validation/ram.json) | 有限输入，主机直接调用实际 Rust 方法，未证明编译器 |
| [汇编仿真](../tests/host/fill_blocks.py) | 直接链接 `entry.S`。M4 与 M7 各 90 组，零长度、最大 64 KiB、不同对齐和数据，检查相邻哨兵、R4–R11、SP、PRIMASK。各 4 个反例分别少写、多写、破坏 R5、改变屏蔽 | QEMU 执行代码，未模拟总线等待或物理最坏时延 |
| [板上用例](../tests/hardware/stand/lifecycle/worker.c) | 在栈下最后一个空闲字、保护区上方第一个可访问字写入不同哨兵。恢复时必须保留，重新开始时必须为零和 0xa5a5a5a5。监督者检查四代脉冲与故障 | 每块板两个哨兵，另检查 data 与 BSS。无法代替对每个 SRAM 单元的观测 |

全覆盖的推论依赖各次实际存储按指令语义完成，且设备、其他核和未受控的异常处理程序没有同时写入此区域。它不证明微架构残留、内存物理擦除、DMA 故障或机器码正确性。时延样本见[本轮镜像与台架](acceptance/PROTECTED_RUNS.md)和[R1 记录](acceptance/TIMING.md)。

## 复现

```powershell
. .scriptsenv.ps1
cargo test -p ss-arm --offline --locked
python tests/acceptance/ram_model.py --json
python tests/host/fill_blocks.py
```

这些命令不会接触板卡。`ram_model.py` 直接调用 Lean、rustc 和主机链接器，不给每个应用构建增加额外证明步骤。实际板卡按[台架流程](BENCH_RUNS.md)选择 `lifecycle` 与 `lock_trace`，用观察命令只读回同一份 ELF 的结果。
