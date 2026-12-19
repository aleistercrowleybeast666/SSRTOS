# 调度与 IPC 基准

本工程是 F407 参考配置。四个 MPU 分区包含五个静态线程，应用直接使用标准 SDK。普通构建和仿真都使用有界测试负载。仿真镜像单独包含返回码。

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

## F407 周期采样

本例显式选择 `kernel.cycle_trace = true`。普通固件在启动时尝试启用 DWT 的 CYCCNT，不复位当前值。仿真构建会排除 DWT 模块。启用实板采样时，负载线程也运行有限次数的空操作，监督线程在采样后停止该应用。该负载不访问外部引脚。

```powershell
python tests/hardware/runner.py cycles examples/benchmark
```

默认仅检查普通固件并打印采集计划。实际读板需要明确的 MCU、板名、探针序列号和台架授权。目标应已运行同一普通固件，等基准完成后再采集。工具会临时暂停 CPU 读取样本和 Flash 段，恢复后比对已验证的 ELF。暂停会影响在途事务和真实时间，禁止在连接执行器、承担实时负载或正在调试的系统上执行。

| 项目 | 起止点或含义 |
| --- | --- |
| thread_id、notify_send、semaphore_take、mutex_lock、queue_send | 特权调用分派前后，仅记录成功返回的内核部分。阻塞路径只到请求已提交 |
| state_write、fanout_write | 单目标状态与多目标发布的分派开销 |
| switch、mpu | 实际切换时 Rust 上下文选择和非空闲分区 MPU 更新，嵌套区间 |
| wake、restart | 通知或重启分派开始到紧接的调度选择命中目标。未命中即丢弃该标记 |
| budget_stop | 耗尽节拍进入 Rust 到调度器选择其他上下文 |
| systick_phase | 读取 SysTick 当前值时的周期内相位，可跨整周期回绕 |
| tick_body | Rust 节拍处理开始至写入调度请求以后 |

每项只保留前 32 个样本。中断序言、硬件压栈、恢复寄存器、返回用户态等区间与 QEMU 跟踪边界不同。采集代码本身也有开销。若计数器不可用、头部不符、正在发布未完成的样本或固件不匹配，则拒绝生成结果。`all_slots_filled` 区分已填满和部分样本。32 位周期差按模减计算，需保证单区间短于一个完整计数周期。外部 IRQ 延迟和物理停止上界仍未知。

`tests/host/cycles.py` 的合成样本、Tcl 离线计划和 QEMU 普通固件检查都不连接开发板。[F407、G474、H743 实测版](../../docs/PERFORMANCE_HARDWARE.md) 另外核对了 CMSIS-DAP 采集的应用完成标记和周期样本。
