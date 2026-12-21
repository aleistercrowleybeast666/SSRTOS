# 工程覆盖与源码复核

[工程验收](MATRIX.md) · [C 覆盖原始统计](../../tests/acceptance/validation/coverage-current.json) · [内核条件方向](../../tests/acceptance/validation/coverage_kernel.json) · [函数及审查摘要](../../tests/acceptance/validation/review-current.json)

## 主机 C 程序

LLVM 23.1.8，O0，分开构建。只对目标文件插桩，主机替身及同一可执行文件中的协作模块不进入分母。MC/DC 统计能独立改变所在决策结果的条件。分支计数排除编译器明示折叠的方向。结果按配置分别给出，不能跨行相加推导完整 SDK、Rust 或目标代码覆盖。

| 测试 | 被测文件 | 函数 | 行 | 分支 | MC/DC | 未成对行列 |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| [console](../../tests/host/console_rx.c) | [console.c](../../examples/shell/console.c) | 2/2 | 75/83 | 36/50 | 7/11 | [15,18](../../examples/shell/console.c#L15)、[15,46](../../examples/shell/console.c#L15)、[50,33](../../examples/shell/console.c#L50)、[84,63](../../examples/shell/console.c#L84) |
| [console_tx](../../tests/host/console_scenarios.c) | [console.c](../../examples/shell/console.c) | 2/2 | 83/83 | 50/50 | 11/11 | — |
| [diagnostics](../../tests/host/service_io.c) | [ss_diagnostics.c](../../sdk/c/src/ss_diagnostics.c) | 4/4 | 63/63 | 42/42 | 13/13 | — |
| [max6675](../../tests/host/max6675.c) | [max6675.c](../../examples/driver/max6675.c) | 1/1 | 21/21 | 10/10 | 2/2 | — |
| [memory](../../tests/host/memory.c) | [ss_memory.c](../../sdk/c/src/ss_memory.c) | 4/4 | 46/46 | 14/14 | N/A | — |
| [shell_1](../../tests/host/shell_bounds.c) | [ss_shell.c](../../sdk/c/src/ss_shell.c) | 18/18 | 531/563 | 304/319 | 92/93 | [255,41](../../sdk/c/src/ss_shell.c#L255) |
| [shell_2](../../tests/host/shell_bounds.c) | [ss_shell.c](../../sdk/c/src/ss_shell.c) | 18/18 | 531/563 | 305/319 | 93/93 | — |
| [storage](../../tests/host/service_io.c) | [ss_storage.c](../../sdk/c/src/ss_storage.c) | 12/12 | 212/212 | 178/178 | 43/43 | — |
| [tmp102](../../tests/host/tmp102.c) | [tmp102.c](../../community/tmp102/drivers/tmp102/tmp102.c) | 5/5 | 81/81 | 36/36 | 8/8 | — |

存储和诊断使用单槽替身注入端口错误、过期、无效长度与元数据、返回队列满及计数回绕。核对拒绝操作不改变文件、部分失败不返回数据、无效应答不覆写调用者输出、满队列只重发应答。这些测试不覆盖真实介质故障或调度器并发。双应用通信另见[三板示例](../../examples/multiboard_demo/system.toml)。

## 内核方向与未覆盖部分

冻结代码复用原 LLVM 条件方向记录，已重新核对受测代码、编译器记录、用例与未覆盖位置。另以稳定版 Rust 复跑边界和队列测试，不插桩，不增加历史覆盖分子。

| 文件 | 已观察 / 源码方向 | 缺少方向与位置 |
| --- | ---: | --- |
| [meter.rs](../../kernel/src/meter.rs) | 22/22 | — |
| [protection.rs](../../kernel/src/protection.rs) | 44/44 | — |
| [scheduler.rs](../../kernel/src/scheduler.rs) | 155/156 | [349,66 false](../../kernel/src/scheduler.rs#L349) |
| [time.rs](../../kernel/src/time.rs) | 142/144 | [86,30 true](../../kernel/src/time.rs#L86)、[394,34 false](../../kernel/src/time.rs#L394) |
| [timers.rs](../../kernel/src/timers.rs) | 12/12 | — |
| [wall.rs](../../kernel/src/wall.rs) | 6/6 | — |

共 381/384。条件方向按源码位置合并泛型实例。[三个未覆盖方向的 Lean 条件说明](../../tests/acceptance/validation/condition_guards.json)增加的测试覆盖计数为 0。缺少完整 Rust MC/DC、最终指令覆盖、全部 ISR 嵌套、真实并发交错、外接链路和独立复核。不能由这些数据推出特定完整性等级。

## 复杂度和需手工复核的位置

圈复杂度反映控制流中相互独立的路径数。本表按语法树估算，在基础路径上计入分支、循环、短路条件和部分语言结构。仅用于确定审查优先级。统计源码条件编译分支的并集，不展开宏、不估算每个单独二进制。独立汇编文件按文件标记，未计入函数分母。审查点包括 unsafe、汇编宏、外部符号、可变静态项等。一处标记不等于一个缺陷或一次已完成的签审。

| 层 | 文件 | 函数 | 超过 15 | 最高值与例子 | 审查点 |
| --- | ---: | ---: | ---: | --- | ---: |
| app | 3 | 40 | 0 | 15 [send](../../app/src/ports.rs#L195) | 0 |
| arch/arm | 30 | 204 | 12 | 69 [service_call](../../arch/arm/services.rs#L254) | 75 |
| arch/common | 2 | 17 | 2 | 24 [call](../../arch/common/runtime.rs#L104) | 20 |
| arch/riscv | 3 | 2 | 0 | 2 [idle](../../arch/riscv/frame.rs#L44) | 9 |
| arch/xtensa | 4 | 2 | 0 | 2 [idle](../../arch/xtensa/frame.rs#L62) | 7 |
| comm | 7 | 107 | 0 | 12 [new](../../comm/src/events.rs#L25) | 0 |
| community/storage | 3 | 9 | 1 | 23 [Media_Resolve](../../community/storage/media_internal.h#L7) | 0 |
| core | 2 | 10 | 0 | 12 [try_from](../../core/src/usb.rs#L25) | 0 |
| driver | 6 | 59 | 0 | 15 [read](../../driver/src/sector.rs#L99) | 0 |
| dynamic | 1 | 17 | 0 | 12 [reserve](../../dynamic/src/lib.rs#L134) | 0 |
| kernel | 7 | 92 | 0 | 14 [apply](../../kernel/src/time.rs#L357) | 0 |
| multicore | 3 | 46 | 0 | 14 [new](../../multicore/src/local.rs#L22) | 0 |
| platform/esp32 | 6 | 21 | 0 | 4 [print](../../platform/esp32/diagnostic.rs#L4) | 20 |
| platform/stm32 | 20 | 164 | 14 | 77 [transfer](../../platform/stm32/src/f407.rs#L284) | 0 |
| sdk | 7 | 157 | 1 | 66 [Shell_Execute](../../sdk/c/src/ss_shell.c#L438) | 120 |
| service | 10 | 76 | 0 | 13 [receive](../../service/extensions/src/udp.rs#L83) | 0 |
| tools/cli | 40 | 281 | 59 | 110 [compile](../../tools/cli/src/build.rs#L393) | 0 |
| tools/config | 20 | 128 | 20 | 316 [validate](../../tools/config/src/validate.rs#L131) | 0 |
| tools/verify | 10 | 46 | 15 | 216 [inspect](../../tools/verify/src/lib.rs#L56) | 0 |

范围包括实际 SDK 输入内的 Rust、C、汇编实现及可选文件系统适配器的本地代码。排除显式测试模块、模型文件、一般声明头、外部库、示例、GUI 和生成代码。每条超过 15 的函数记录在摘要的 `over_limit` 中。针对 ARM 的系统调用分发、设备传输和 Shell 分发，按命令逐条复核调用者权限、长度、拒绝后的副作用、锁和清理，结合对应分支测试与最终链接布局。对长配置验证函数优先补拒绝反例。没有单纯为降低数字而改动稳定内核。

## 复查

`python tests/acceptance/source_inventory.py` 重算并比对摘要。加 `--write target/review-tables` 可在新目录展开函数表和审查点 CSV。`python tests/acceptance/coverage_c.py --check` 核对配置、原始计数和缺口。去掉选项会重跑仪器化测试。`python tests/acceptance/coverage_kernel.py --stable` 重跑主机用例。相关工具未做独立资格鉴定。
