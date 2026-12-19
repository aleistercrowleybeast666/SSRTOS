# SSRTOS ABI v1

公开函数按 `ss_层级_对象_动作` 命名。C11 使用 [ss_core.h](../sdk/c/include/ss_core.h)，Rust 使用 [ss-core](../core/src/lib.rs)。C 编译使用 -fno-short-enums。32 位小端 ARM AAPCS，带 FPU 的参考目标使用 hard float。跨 ABI 不展开异常，不传 Rust 引用、切片、枚举负载或 C 位域。

|类型|布局与语义|
|---|---|
|SsId|u16，65535 无效|
|SsTick|u32 单调模计数，单位为配置的 tick|
|SsHandle|slot u16，owner u16，generation u32，8 字节，对齐 4|
|SsRegion|base u32，size u32，8 字节。空区域和溢出无效|
|SsResult|有符号 32 位枚举。0 成功，负值见头文件。保持既有编号|

有限相对等待范围为 0 到 2147483647。0 为立即返回，UINT32_MAX 为无限等待（仅限允许的操作）。调用者与计时源须在半周期内观察有限期限。_try 不睡眠，_isr 只允许在已接入内核中断协议的中断中使用。未标注的应用调用仅限线程。所有权随句柄转移或归还结束，旧代数不可重复使用。

## ARM 线程 ABI

以下入口不允许直接从 ISR 调用。寄存器 r12 为调用号，r0..r3 为参数，r0 返回状态或标量。用户控制的参数须经内核检查。共享等待队列有界为 N 个线程，P 为 32 级优先级。阻塞时的墙钟等待时间另计。

|函数与参数|行为和错误|可调度|权限与代价|
|---|---|---|---|
|ss_kernel_time_now()|返回当前 tick|否|本线程，O(1)|
|ss_kernel_time_sleep(ticks)|相对延时，0 让出，超半周期 INVALID|是|本线程，入队 O(1)|
|ss_kernel_thread_yield()|移到同优先级尾部|是|本线程，O(1)|
|ss_kernel_thread_id()|返回 0 起的构建期 ID|否|本线程，O(1)|
|ss_kernel_thread_exit()|终止，不返回|是|本线程，O(1)|
|ss_comm_notify_send(target,bits)|非阻塞按位或，0 位 INVALID，无槽 UNSUPPORTED，越权 DENIED|是|同应用，O(1)|
|ss_comm_notify_wait(timeout)|等待任意位，不消费，0 无位 WOULD_BLOCK，超时 TIMEOUT|是|自己的槽，入队 O(1)|
|ss_comm_notify_take_try()|取出并清零，空或没有槽返回 0|否|自己的槽，O(1)|

调度选择在无掩码过滤时通过优先级位图取队首。启用分区后最多遍历 P 级和 N 个线程。超时处理 O(N)。运行线程仍在就绪队列中。Idle 独立使用 256 字节 PSP，异常使用单独的 MSP。
