# 调度与 IPC 基准

本工程是 F407 参考配置。四个 MPU 分区包含五个静态线程，应用直接使用标准 SDK。普通构建不会启动仿真忙循环。仿真镜像单独包含返回码和预算测试。

```powershell
. .\scripts\env.ps1
ss build examples/benchmark
ss test examples/benchmark
python tests/performance/qemu_bench.py
```

默认在 SDK 根目录运行，输出 `target/acceptance/benchmark.md` 和 `benchmark.json`。对复制件使用 `--project <目录>`，输出目录可用 `--output <目录>` 指定。脚本读取 `SSRTOS_CLI` 或本地开发版 CLI，运行前后核对镜像与构建输入。仿真跟踪保存在系统临时目录，完成后移除大文件。每轮保留按操作分组的原始样本、地址和跟踪参数。

## 如何读结果

- 每轮 32 次重复，IPC 含两次操作时标明操作对，不能直接除二推算单次代价。通知到唤醒、上下文切换和 MPU 区间相互包含。
- `exercise.c` 的汇编标签不插入测量指令。按各分区 ELF 符号定位，入口包含参数准备，间隔为左闭右开。重启测到新线程入口，包含重置 8 KiB 分区、IPC 失效、线程重建和重新调度。
- MPU 子区间从代码区编码调用前到保护区写入返回后。代码布局改变、三次写入无法识别、运行未到达成功标签、采样数不符时拒绝出报告。
- `TickPrologue` 只计 SysTick 处理程序到 Rust 函数的入口。`TimerWake` 经过计时和调度直到睡眠返回。`BudgetStop` 的起点是负载线程用尽配额时的 SysTick 入口，终点是另一个上下文的第一条跟踪记录。均未覆盖硬件中断源到异常入口或此前屏蔽中断时间。
- 跟踪基于 [QEMU 单指令翻译块](https://www.qemu.org/docs/master/system/invocation.html) 和 [TCG 指令计数](https://www.qemu.org/docs/master/devel/tcg-icount.html)。测试以 `-d exec,nochain` 记录翻译块入口，保留额外中断，不进行估算扣除。默认 `--shift 3`，可以用 `--shift 2` 改变中断相位。不能将计数换算成真机 CPU 周期。
- 可用 `--repeat 1` 进行快速检测。多轮相同仅表示这个代理机与参数下可复现。实板时钟、等待状态、总线冲突、外部 IRQ 响应和 WCET 仍需独立证据。
