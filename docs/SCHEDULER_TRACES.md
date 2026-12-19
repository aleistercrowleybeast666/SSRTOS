# 处理器定时中断与调度轨迹

每种配置运行 128 个主帧。8 个节拍的事件字节依次为 `00 14 29 03 02 02 02 ca`。对照源是 [Lean 调度模型](../proof/SSPartition.lean)，中断路径调用实际的 CoreState 和 Schedule。测试前另行检查[异常现场模型](../proof/SSFrame.lean)，合计 25 条定理。

每种配置都执行 1,024 个节拍、512 次运行者切换和一次 32 位软件时钟回绕。三个始终就绪且故意不完成作业的线程共报告 384 个预期时限事件。三个线程和空闲路径依次占用 256、128、512、128 个节拍。运行中每次都核对选择、预算、时限和工作计数。执行结束后逐字节比对完整轨迹。

|目标|仿真板|仿真 CPU|中断号|每节拍计数|现场检查|
|---|---|---|---:|---:|---|
|cortex-m4|netduinoplus2|cortex-m4|15|336,000|整数与标量浮点，两种对齐|
|cortex-m7|mps2-an500|cortex-m7|15|50,000|整数与标量浮点，两种对齐|
|cortex-m0|microbit|cortex-m0|15|32,000|整数，两种对齐|
|cortex-m0plus|microbit|cortex-m0 代理|15|32,000|整数，两种对齐|
|cortex-m3|netduino2|cortex-m3|15|240,000|整数，两种对齐|
|cortex-m1|microbit|cortex-m0 代理|15|32,000|整数，两种对齐|
|cortex-m23|mps2-an505|cortex-m33 代理|15|40,000|整数，两种对齐|
|cortex-m33|mps2-an505|cortex-m33|15|40,000|整数与标量浮点，两种对齐|
|cortex-m35p|mps2-an505|cortex-m33 代理|15|40,000|整数与标量浮点，两种对齐|
|cortex-m52|mps3-an547|cortex-m55 代理|15|64,000|整数与标量浮点，两种对齐|
|cortex-m55|mps3-an547|cortex-m55|15|64,000|整数与标量浮点，两种对齐|
|cortex-m85|mps3-an547|cortex-m55 代理|15|64,000|整数与标量浮点，两种对齐|
|cortex-r5|realview-eb|cortex-r5|36|2,000|整数|
|cortex-r52|mps3-an536|cortex-r52|30|125,000|整数|
|rv32|virt|rv32|7|20,000|整数|
|rv64|virt|rv64|7|20,000|整数|

QEMU emulator version 10.0.2。时钟使用仿真机型给出的定时器输入值，频率为 500 Hz。表中 M 系列的中断号是异常号 15，R 系列是 GIC 中断号，RISC-V 是机器定时器中断原因号。每个配置还运行一个错误的整数现场样本。表中有浮点检查的配置另运行一个错误的 S31 样本。错误现场须在恢复前被识别。

每个 Cortex-M 测试链接 SDK 的复位入口、SVC、SysTick、PendSV 和帧范围检查。调度回调及工作线程由测试程序提供。各线程均不主动让出，空闲路径也用计数循环观测。该结果不能推断所有生产路径正确，也不能用于实板延迟估计或 WCET。指令集代理不等同于该型号的硬件实现。

[原始记录与源码摘要](../tests/performance/results/architecture-traces.json) · [复现与时钟来源](../tests/architecture/README.md) · [实时性假设](ARCHITECTURE_TIMING.md)
