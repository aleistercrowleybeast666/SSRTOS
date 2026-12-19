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
