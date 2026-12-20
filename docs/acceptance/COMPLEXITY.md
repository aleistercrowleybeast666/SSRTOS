# 哪些构建涉及复杂函数

[验收导航](README.md) · [完整源码清单](SOURCE.md) · [P43 判据](PROTECTION.md#p43) · [配置与符号数据](../../tests/acceptance/validation/config_complexity.json) · [复核脚本](../../tests/acceptance/config_complexity.py)

在 104 个实板基线工况上，逐份核对最终主 ELF 和原始编译命令文件的摘要，并检查 6 份编入 Shell 源文件的应用 ELF。对源码估值超过 15 的 27 个函数，有 22 个进入了配置候选范围，16 个能匹配到至少一个独立文本符号。完整源码的复杂度判据仍为 **FAIL**。这些结果用来安排复查顺序，不能用于跳过受影响的测试。

## 先看哪几项

- **内核服务入口**。`runtime.syscall`、`mpu.check_layout` 和 `timing.overrun` 都出现在 45 份 Protected 目标中。改动后复测入口参数、MPU 建立、帧拒绝、超限和计费。特别核对 O0 下拆分调用带来的栈和屏蔽时间变化。

- **设备分派**。按 MCU 查看 `transfer` 和 `init`。优先验证定时器、ADC、设备权限、DMA 停止和分步传输。使用同一套寄存器顺序、失败时回收和时限判据，保留各芯片的独立观察。

- **IPC 与服务**。`ipc.ipc_call` 的条件编译影响很大，必须覆盖消息、事件、互斥锁和等待集的不同组合。服务与 Shell 在 Standard 中可能只有调用方符号。拆分时分别检查命令授权、非法参数、回复与队列上限。

## 源码与最终制品

S 表示 Standard，P 表示 Protected。配置列为可能涉及的工况数。符号列为由 nm 在最终文本段找到同名独立定义的工况数。末列只统计这些定义本身的字节数，未加被调函数或内联副本。横线表示没有对应数据。

| 函数 | 全源码 | 按配置估值 | 配置 S | 配置 P | 符号 S | 符号 P | 符号字节 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [`f407.transfer`](../../platform/stm32/src/f407.rs#L279) | 77 | 72–77 | 3 | 6 | 0 | 6 | 490–608 |
| [`services.service_call`](../../arch/arm/services.rs#L254) | 69 | 6–69 | 9 | 0 | 0 | 0 | — |
| [`ss_shell.Shell_Execute`](../../sdk/c/src/ss_shell.c#L438) | 66 | 66 | 6 | 0 | 0 | 0 | — |
| [`ipc.ipc_call`](../../arch/arm/ipc.rs#L365) | 58 | 11–46 | 15 | 9 | 6 | 9 | 302–1550 |
| [`sd.step`](../../platform/stm32/src/sd.rs#L216) | 53 | — | 0 | 0 | 0 | 0 | — |
| [`f103.transfer`](../../platform/stm32/src/f103.rs#L188) | 50 | — | 0 | 0 | 0 | 0 | — |
| [`driver.driver_call`](../../arch/arm/driver.rs#L92) | 49 | 24–36 | 11 | 18 | 3 | 18 | 856–1252 |
| [`h743.transfer`](../../platform/stm32/src/h743.rs#L361) | 45 | 40–45 | 4 | 6 | 0 | 6 | 412–534 |
| [`f407.init`](../../platform/stm32/src/f407.rs#L65) | 44 | 44 | 3 | 6 | 0 | 6 | 238–518 |
| [`runtime.syscall`](../../arch/arm/runtime.rs#L438) | 42 | 18–28 | 59 | 45 | 0 | 45 | 976–1210 |
| [`g474.transfer`](../../platform/stm32/src/g474.rs#L172) | 39 | 34–39 | 4 | 6 | 0 | 6 | 352–526 |
| [`h743.init`](../../platform/stm32/src/h743.rs#L125) | 37 | 37 | 4 | 6 | 0 | 6 | 244–398 |
| [`dynamic.dynamic_call`](../../arch/arm/dynamic.rs#L72) | 35 | — | 0 | 0 | 0 | 0 | — |
| [`g474.init`](../../platform/stm32/src/g474.rs#L61) | 34 | 29 | 4 | 6 | 0 | 6 | 244–812 |
| [`sdram.plan`](../../platform/stm32/src/sdram.rs#L57) | 30 | 30 | 11 | 45 | 0 | 0 | — |
| [`f103.init`](../../platform/stm32/src/f103.rs#L140) | 28 | — | 0 | 0 | 0 | 0 | — |
| [`usb.control`](../../platform/stm32/src/usb.rs#L258) | 26 | — | 0 | 0 | 0 | 0 | — |
| [`services.snapshot`](../../arch/arm/services.rs#L150) | 23 | 12–23 | 6 | 0 | 6 | 0 | 296–648 |
| [`bus.resolve`](../../platform/stm32/src/bus.rs#L110) | 21 | 21 | 0 | 2 | 0 | 2 | 370 |
| [`ipc.transfer_bytes`](../../arch/arm/ipc.rs#L265) | 21 | 21 | 3 | 0 | 3 | 0 | 464–468 |
| [`timer.command`](../../platform/stm32/src/timer.rs#L100) | 21 | 21 | 3 | 6 | 0 | 6 | 750 |
| [`timing.overrun`](../../arch/arm/timing.rs#L78) | 21 | 16–18 | 21 | 45 | 0 | 45 | 1288–1430 |
| [`apps.port_call`](../../arch/arm/apps.rs#L114) | 20 | 20 | 9 | 42 | 9 | 42 | 1268–1628 |
| [`blocks.pool_call`](../../arch/arm/blocks.rs#L70) | 20 | 20 | 3 | 0 | 0 | 0 | — |
| [`driver.fdcan_call`](../../arch/arm/driver.rs#L309) | 18 | 18 | 2 | 0 | 0 | 0 | — |
| [`mpu.check_layout`](../../arch/arm/mpu.rs#L28) | 17 | 17 | 39 | 45 | 0 | 45 | 852 |
| [`bus.i2c`](../../platform/stm32/src/bus.rs#L291) | 16 | 16 | 0 | 2 | 0 | 0 | — |

按函数和工况配对得到 514 项候选，其中 499 项在筛选后仍超过 15。工具精确匹配了 275 项独立定义。同一个函数可以出现在多个目标中。此表不包括另行测试的 `pipeline` 或 F103 交叉构建。

## 口径和限制

1. 对照[原始函数表](../../tests/acceptance/validation/functions.csv)和[输入身份](../../tests/acceptance/validation/firmware.json)。按实际 rustc 标志、模块、芯片后端和 C 编译命令挑选候选。模块编入不表示外设启用。例如 `sdram` 在芯片库里无条件声明，`sdram.plan` 的候选数量不能用于宣称外部存储器接入。

2. 在语法树副本中移除不生效的 `#[cfg]` 匹配臂及语句，再按同一算法计算。保留 `cfg!` 常量、宏和未经优化的其他条件。Shell 的目标函数内部没有预处理条件。该估值不能代替实际机器码的控制流复杂度。

3. 按最终 ELF、应用 ELF 与固件中嵌入的应用字节核对文件，按反修饰后的完整函数名匹配。Standard 的运行时使用 `opt-level=s`，本次 Protected 使用 `opt-level=0`。优化、内联、单态化和符号改名都可能影响匹配。没有同名符号不表示可以移除测试，有同名符号也不能证明执行过该路径。

## 如何复查

```powershell
python tests/acceptance/config_complexity.py --check --function f407.transfer
python tests/acceptance/config_complexity.py --projections
python tests/host/config_screen.py
```

第一条按归档列出具体构建、地址和大小。后两条需安装[语法分析依赖](../../tests/assurance/requirements.txt)。若保留了原始 104 份构建，包括原始命令文件，可将 `--projections` 换成 `--standard <Standard工程父目录> --protected <Protected工程父目录>`，在本地重跑符号和语法检查。异目录重建导致原始命令发生变化时保留 [F44](FUNCTIONS.md#f44) 的严格差异。

此次符号工具为 GNU nm (Arm GNU Toolchain 14.3.Rel1 (Build arm-14.174)) 2.44.0.20250616。该清单只用于确定复查范围。
