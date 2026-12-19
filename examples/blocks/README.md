# 同一应用内的固定块与所有权交接

这个例子模拟一端填入采样值，另一端原地校准并返回。数据始终位于应用自己的 SRAM。内核为每块保存当前所有者、状态和代数，排队的只是槽号。两个线程需要彼此信任。

```powershell
ss new MyBlocks blocks
ss test MyBlocks
ss verify MyBlocks --simulation
ss build MyBlocks
ss verify MyBlocks
```

## 怎样观察

默认选择 STM32F407VET6 和 Standard MPU。配置和源文件可在 [system.toml](system.toml)、[source.c](source.c)、[transform.rs](transform.rs) 查看。QEMU 自检执行 256 轮，成功时显示 `RESULT 0 FAULTS 0`。实体固件不访问外设引脚，循环运行并输出 `s_blocks_report` 供调试器读取。

1. C 线程验证重复归还、无效接收人、错误所有者、跨池访问、容量耗尽、旧代数及归还后清零。
2. C 按顺序取得 3 块各 64 B 的缓冲区，写入序号、地址数值和样本，依次送给 Rust。内核的等待集此时对 C 仍为空。
3. Rust 在等待集里看到投递给自己的数据，取最早到达的块。它比较地址和序号，再就地异或样本，调用 `Block::send` 交还所有权。
4. C 取得新代数，核对样本、地址和顺序后释放。每块完成一次往返会经历两次转交。单独的 16 B 池用来检查 Rust Drop 和显式归还。

修改容量后需同步应用契约。例如调成两个样本块时，第三次申请会失败。修改 `threads` 顺序时，以生成的 `SS_THREAD_TRANSFORM_RUN` 和 `THREAD_SOURCE_RUN` 为准。示例还假定 samples 是整个工程第一个池，额外检查槽号从 0 开始。一般应用只需原样保存句柄，不能依靠槽号猜测物理地址。

## 查看实际地址与成本

在 `.ss/simulation/image.json` 查看 `applications[0].ipc_pool_base` 和 `ipc_pool_payload`。默认数据区是 208 B，包含在应用的 8192 B 分区内。`ram.compiler_layout.ipc` 为内核记录，不包含应用数据。在 SSStudio 选择“资源分析”可以看到这些字段。

`SsBlockHandle` 和 `SsBlockView` 本身放在调用者当前栈上。原始指针只有在当前线程持有同一代数期间可用。C 必须在成功发送或释放后立即放弃视图，Rust 通过可变借用约束作用域。线程间交接不会更改应用内部 MPU 映射。跨应用必须使用有权限边界的端口。不要把块池指针交给 DMA 或长期保存在全局变量。
