# 周期任务实板采样

确定要测量的区间时，先看 [任务指令路径](JOB_PATHS.md)。若要观察某个编译结果在板上的一次执行，可在 `system.toml` 的 `[kernel]` 中设置 `job_trace = true`。也可在 SSStudio 的内核页展开“采样与调度记录”，选择“周期任务执行记录”。

## 测量区间

每个静态线程独立记录。起点是第一次选中线程且即将恢复寄存器的时刻。终点是内核成功处理本次 `ss_kernel_job_complete` 后、向异常栈写回状态之前的时刻。起点以后发生的调度、中断、抢占和采样开销都会计入周期差。没有计入第一次被选中前的等待、完成调用返回及之后的下一次切换。查看释放响应和停止延迟时，请另用 [逐节拍记录](DISPATCH.md) 和 [实时性分析](REALTIME.md)。

- `elapsed_cycles` 是上述两个时间戳之差。`to_completion_entry` 到完成服务主体之前为止，已经包含该次 SVC 的异常入口及栈检查。
- `completion_body` 仅计完成服务主体。`syscall_bodies` 是本次任务所有服务主体的周期差之和，`largest_syscall_body` 是其中的最大值。它们互相重叠，不能直接相加。
- `first_elapsed` 是该线程首次完成的记录，`later_elapsed` 汇总其余记录。`one_dispatch_same_tick` 只统计分派一次且未跨节拍的任务。其他异常仍可发生在同一节拍内。
- `crossed_tick` 和 `redispatched` 分别统计跨节拍和被再次分派的次数。DWT 在低功耗状态下可能暂停。睡眠、外部中断和探针行为均会影响观测。记录未校准墙钟时间，无法直接得出 WCET。

## 使用条件

支持 STM32F407、G474、H743 的 Standard 工程，使用 MPU、主 SRAM、固定节拍和主帧。所有线程静态创建，声明非零周期。关闭故障恢复和数据缓存。`job_trace`、`schedule_trace`、`cycle_trace` 一次选一种。仿真不包含 DWT 任务采样逻辑。该功能不开放用户态周期计数器读写。

记录在 64 次完成时冻结。没有 DWT、读取到停止的计数器、服务返回失败、隔离异常、超期、预算耗尽、状态溢出或计时无法可靠区分回绕时，会拒绝提交有效捕获。一次未完成的任务不会生成成功样本。若持续等待或者同一项工作中有阻塞，不能从其他线程的完成数推断它的进度。

## 在本地重建

```powershell
. .\scripts\env.ps1
cargo build --locked -p ss-cli -p ss-verify
python tests/hardware/prepare.py f407ve jobs
ss build target/boards/f407ve-jobs
ss verify target/boards/f407ve-jobs
ss cycles target/boards/f407ve-jobs --adapter cmsis-dap
python tests/hardware/accept.py f407ve jobs
python tests/host/job_sampling.py --matrix
```

上面均为离线命令。实际操作见[台架步骤](../tests/hardware/README.md)，仅对已授权并隔离负载的目标执行。脚本在烧录后留出至少 3.25 s 供这组使用 500 Hz 节拍、80 ms 任务周期的双线程样例完成 32 轮。取得数据时短暂停核，校验加载段和当前时钟来源，结束后恢复。若不能完整收集 64 条，则不归档成功记录。

## SSJ1 存储格式

小端 32 位字。8 字头部记录 SSJ1、版本 1、DWT 状态、名义 CPU 频率、每节拍周期数、线程数、已提交行数和无效标志。每行 11 个字，依次为线程号、首次分派节拍、完成节拍、首次分派时间戳、完成服务开始与结束时间戳、分派次数、服务调用次数、服务主体累计与最大周期、按低字节优先排列的前四个服务号。服务号超过 255 时记为 255。各行按完成顺序写入，固定区占用 2,848 B，另为每个线程保留 44 B 中间状态。

双任务样例额外检查释放窗口、完成顺序和调用号。采样线程依次调用 65、64，控制线程依次调用 1、65、64。其他项目不会强加上述顺序。关闭采样开关后，独立校验器要求两个采样符号均不存在。
