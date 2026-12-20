# 内核和移植源码复核

[验收导航](README.md) · [按目标配置拆分](COMPLEXITY.md) · [范围与摘要](../../tests/acceptance/validation/source_review.json) · [函数表](../../tests/acceptance/validation/functions.csv) · [unsafe 和汇编位置](../../tests/acceptance/validation/unsafe_asm.csv)

## 分层结果

圈复杂度估计一个函数中独立控制流路径的数量。这里用语法树估算，起点为 1，条件、循环、短路逻辑、问号传播、匹配分支和守卫等会增加计数。超过 15 是本次复核线，不代表测得时延或一定存在错误。下表把主机工具、应用侧 SDK 和运行时分开。

| 层 | 文件 | 函数 | 超过 15 | 最大 | 最高项示例 | 待审位置 |
| --- | --- | --- | --- | --- | --- | --- |
| app | 3 | 40 | 0 | 15 | [send](../../app/src/ports.rs#L195) | 0 |
| arch/arm | 30 | 204 | 12 | 69 | [service_call](../../arch/arm/services.rs#L254) | 75 |
| comm | 7 | 107 | 0 | 12 | [new](../../comm/src/events.rs#L25) | 0 |
| core | 2 | 10 | 0 | 12 | [try_from](../../core/src/usb.rs#L25) | 0 |
| driver | 6 | 59 | 0 | 15 | [read](../../driver/src/sector.rs#L99) | 0 |
| dynamic | 1 | 17 | 0 | 12 | [reserve](../../dynamic/src/lib.rs#L134) | 0 |
| kernel | 7 | 92 | 0 | 14 | [apply](../../kernel/src/time.rs#L357) | 0 |
| platform/stm32 | 19 | 159 | 14 | 77 | [transfer](../../platform/stm32/src/f407.rs#L279) | 0 |
| sdk | 5 | 141 | 1 | 66 | [Shell_Execute](../../sdk/c/src/ss_shell.c#L438) | 120 |
| service | 10 | 76 | 0 | 13 | [receive](../../service/extensions/src/udp.rs#L83) | 0 |
| tools/cli | 36 | 248 | 50 | 105 | [compile](../../tools/cli/src/build.rs#L376) | 0 |
| tools/config | 14 | 70 | 13 | 310 | [validate](../../tools/config/src/validate.rs#L131) | 0 |
| tools/verify | 10 | 46 | 15 | 208 | [inspect](../../tools/verify/src/lib.rs#L56) | 0 |

脚本按当前固件基线中列出的 C、Rust 与 ARM 汇编源文件扫描，过滤测试模块和单独测试文件。扫描的是声明源，包含条件编译分支，未穷举宏展开、生成代码、所有头文件、预编译库和依赖。汇编每个文件列一项，Rust 另列 unsafe、外部声明、可变静态和内联汇编。未列出 Rust unsafe 不代表不存在外设或硬件假设。

## 优先审查的运行时与 SDK 函数

| 层 | 估值 | 函数 | 位置 |
| --- | --- | --- | --- |
| platform/stm32 | 77 | [transfer](../../platform/stm32/src/f407.rs#L279) | `platform/stm32/src/f407.rs` L279 |
| arch/arm | 69 | [service_call](../../arch/arm/services.rs#L254) | `arch/arm/services.rs` L254 |
| sdk | 66 | [Shell_Execute](../../sdk/c/src/ss_shell.c#L438) | `sdk/c/src/ss_shell.c` L438 |
| arch/arm | 58 | [ipc_call](../../arch/arm/ipc.rs#L365) | `arch/arm/ipc.rs` L365 |
| platform/stm32 | 53 | [step](../../platform/stm32/src/sd.rs#L216) | `platform/stm32/src/sd.rs` L216 |
| platform/stm32 | 50 | [transfer](../../platform/stm32/src/f103.rs#L188) | `platform/stm32/src/f103.rs` L188 |
| arch/arm | 49 | [driver_call](../../arch/arm/driver.rs#L92) | `arch/arm/driver.rs` L92 |
| platform/stm32 | 45 | [transfer](../../platform/stm32/src/h743.rs#L361) | `platform/stm32/src/h743.rs` L361 |
| platform/stm32 | 44 | [init](../../platform/stm32/src/f407.rs#L65) | `platform/stm32/src/f407.rs` L65 |
| arch/arm | 42 | [syscall](../../arch/arm/runtime.rs#L438) | `arch/arm/runtime.rs` L438 |
| platform/stm32 | 39 | [transfer](../../platform/stm32/src/g474.rs#L172) | `platform/stm32/src/g474.rs` L172 |
| platform/stm32 | 37 | [init](../../platform/stm32/src/h743.rs#L125) | `platform/stm32/src/h743.rs` L125 |
| arch/arm | 35 | [dynamic_call](../../arch/arm/dynamic.rs#L72) | `arch/arm/dynamic.rs` L72 |
| platform/stm32 | 34 | [init](../../platform/stm32/src/g474.rs#L61) | `platform/stm32/src/g474.rs` L61 |
| platform/stm32 | 30 | [plan](../../platform/stm32/src/sdram.rs#L57) | `platform/stm32/src/sdram.rs` L57 |
| platform/stm32 | 28 | [init](../../platform/stm32/src/f103.rs#L140) | `platform/stm32/src/f103.rs` L140 |
| platform/stm32 | 26 | [control](../../platform/stm32/src/usb.rs#L258) | `platform/stm32/src/usb.rs` L258 |
| arch/arm | 23 | [snapshot](../../arch/arm/services.rs#L150) | `arch/arm/services.rs` L150 |
| arch/arm | 21 | [transfer_bytes](../../arch/arm/ipc.rs#L265) | `arch/arm/ipc.rs` L265 |
| arch/arm | 21 | [overrun](../../arch/arm/timing.rs#L78) | `arch/arm/timing.rs` L78 |
| platform/stm32 | 21 | [resolve](../../platform/stm32/src/bus.rs#L110) | `platform/stm32/src/bus.rs` L110 |
| platform/stm32 | 21 | [command](../../platform/stm32/src/timer.rs#L100) | `platform/stm32/src/timer.rs` L100 |
| arch/arm | 20 | [port_call](../../arch/arm/apps.rs#L114) | `arch/arm/apps.rs` L114 |
| arch/arm | 20 | [pool_call](../../arch/arm/blocks.rs#L70) | `arch/arm/blocks.rs` L70 |
| arch/arm | 18 | [fdcan_call](../../arch/arm/driver.rs#L309) | `arch/arm/driver.rs` L309 |
| arch/arm | 17 | [check_layout](../../arch/arm/mpu.rs#L28) | `arch/arm/mpu.rs` L28 |
| platform/stm32 | 16 | [i2c](../../platform/stm32/src/bus.rs#L291) | `platform/stm32/src/bus.rs` L291 |

### 如何处理这些函数

1. 优先审查 MPU 布局、syscall、overrun 和涉及取消的分支。先固化拒绝条件、状态变更顺序及错误返回值。拆分后按相同输入对照结果，再核对异常帧、栈和屏蔽时长。

2. 对服务和 IPC 分派按服务族分出纯检查与执行函数。保留入口的身份及输出范围核对。以 IPC 组合、权限、持锁故障、重建和预算轨迹作回归。不要把分支藏进间接调用表。

3. 对芯片 transfer 和 init 按外设拆分。保留每一条 MMIO 顺序、超时和回收动作，按芯片分别验证。内部回环不能替代外部波形。

4. Shell_Execute 位于应用侧 SDK。拆出命令解析后重跑 145 条串口请求和权限拒绝，另测非特权下的栈使用。工具层按配置、编译和制品核验分别做差分，不能折算为运行时代码。

### 审核边界

静态检查采用[移植源码套件](../PORT_STATIC.md)，独立于实板和 Lean。CPU 代理执行与真实板卡另行报告。还需要逐项审查指针有效期、独占借用、跨异常同步、栈与浮点帧、缓存及屏障，完成当前版本的决策与条件覆盖。旧 A26 的覆盖率不能外推。此次未为降低数字而改变已实测的执行路径。

在已安装 [Python 解析器依赖](../../tests/assurance/requirements.txt) 的环境运行 `python tests/acceptance/source_inventory.py`。扫描结果与保存文件逐字节比较。
