# Cortex-M 工程模板

[验收导航](README.md) · [完整模板结果](../../tests/acceptance/validation/STM32.json) · [新建选项](../../tests/acceptance/validation/starters.json)

39 个 STM32 目标模板从无 .ss 目录的副本编译。每个目标都核对了 Flash 布局、ELF 和二进制摘要，35 个另有可运行仿真。物理设备初始化的四个模板 f103_adc、sd_read、sd_fat、stepped_io 均按预期拒绝仿真。SS512 没有产生仿真通过记录。

使用 `ss new <新目录> <模板>` 创建副本。表中型号为默认模板。Flash 和 RAM 为目标镜像字节数，含应用、内核、静态栈和预留空间。左侧模板可打开原始配置。仿真执行不能证明板级外设。

| 模板 | 目标 | 模式 | Flash B | RAM B | 制品 | 仿真 | 目标 ELF 前缀 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="benchmark"></a>[benchmark](../../examples/benchmark) | STM32F407VGT6 | Standard | 25505 | 61120 | PASS | PASS | `56e2028a7df7` |
| <a id="blocks"></a>[blocks](../../examples/blocks) | STM32F407VET6 | Standard | 22369 | 25472 | PASS | PASS | `2dfed7d36b7e` |
| <a id="bus"></a>[bus](../../examples/bus) | STM32F407VGT6 | Standard | 9476 | 10520 | PASS | PASS | `bd83e17bd8ff` |
| <a id="c_app"></a>[c_app](../../examples/c_app) | STM32F407VGT6 | Standard | 6648 | 6584 | PASS | PASS | `e9645509b0c7` |
| <a id="components"></a>[components](../../examples/components) | STM32F407VGT6 | Standard | 8648 | 7192 | PASS | PASS | `6d09a68f8db6` |
| <a id="comprehensive"></a>[comprehensive](../../examples/comprehensive) | STM32F407VGT6 | Standard | 35961 | 78304 | PASS | PASS | `f49175c3a798` |
| <a id="control_loop"></a>[control_loop](../../examples/control_loop) | STM32F407VET6 | Standard | 18493 | 25760 | PASS | PASS | `164ce6dd8628` |
| <a id="driver"></a>[driver](../../examples/driver) | STM32F407VGT6 | Standard | 13549 | 25400 | PASS | PASS | `d6c9f1c57a2e` |
| <a id="dynamic"></a>[dynamic](../../examples/dynamic) | STM32F407VGT6 | Standard | 12472 | 8344 | PASS | PASS | `1035643129c6` |
| <a id="events"></a>[events](../../examples/events) | STM32F407VET6 | Standard | 10700 | 9264 | PASS | PASS | `7c731d6011ed` |
| <a id="f103"></a>[f103](../../examples/f103) | STM32F103C8T6 | Standard | 2252 | 2704 | PASS | PASS | `aed30506833c` |
| <a id="f103_adc"></a>[f103_adc](../../examples/f103_adc) | STM32F103C8T6 | Standard | 3232 | 5568 | PASS | N/A · SS512 | `2509fa086b8c` |
| <a id="firmware_check"></a>[firmware_check](../../examples/firmware_check) | STM32F407VET6 | Standard | 72261 | 49952 | PASS | PASS | `05c8e20a2e44` |
| <a id="frames"></a>[frames](../../examples/frames) | STM32F407VET6 | Standard | 13780 | 8760 | PASS | PASS | `e73b72e7ddf3` |
| <a id="g474"></a>[g474](../../examples/g474) | STM32G474RET6 | Standard | 2476 | 5264 | PASS | PASS | `7edc9171f1c7` |
| <a id="h743"></a>[h743](../../examples/h743) | STM32H743ZIT6 | Standard | 3152 | 5264 | PASS | PASS | `2d181e2aba95` |
| <a id="incremental"></a>[incremental](../../examples/incremental) | STM32F407VGT6 | Protected | 66718 | 66984 | PASS | PASS | `2f3c6c19d268` |
| <a id="ipc"></a>[ipc](../../examples/ipc) | STM32F407VGT6 | Standard | 9756 | 7664 | PASS | PASS | `2411152cb5eb` |
| <a id="minimal"></a>[minimal](../../examples/minimal) | STM32F407VGT6 | Standard | 2484 | 2704 | PASS | PASS | `5ac28f9831b6` |
| <a id="minimal_led"></a>[minimal_led](../../examples/minimal_led) | STM32F407VGT6 | Standard | 3308 | 5288 | PASS | PASS | `c81004d52224` |
| <a id="mixed"></a>[mixed](../../examples/mixed) | STM32F407VGT6 | Standard | 5828 | 6536 | PASS | PASS | `058ab22a9c7d` |
| <a id="observer"></a>[observer](../../examples/observer) | STM32F407VET6 | Standard | 17641 | 38872 | PASS | PASS | `414fa1e2a9b1` |
| <a id="partition"></a>[partition](../../examples/partition) | STM32F407VET6 | Standard | 15753 | 62584 | PASS | PASS | `1d0fb1d79d63` |
| <a id="protected_access"></a>[protected_access](../../examples/protected_access) | STM32F407VGT6 | Protected | 66866 | 67120 | PASS | PASS | `bf364a0c0c2c` |
| <a id="protected_device"></a>[protected_device](../../examples/protected_device) | STM32F407VGT6 | Protected | 73030 | 67008 | PASS | PASS | `6f6923f6d714` |
| <a id="protected_memory"></a>[protected_memory](../../examples/protected_memory) | STM32F407VGT6 | Protected | 69870 | 116704 | PASS | PASS | `2c52b72a22dc` |
| <a id="protected_records"></a>[protected_records](../../examples/protected_records) | STM32F407VET6 | Protected | 80118 | 67440 | PASS | PASS | `fa2700483c3a` |
| <a id="protected_recovery"></a>[protected_recovery](../../examples/protected_recovery) | STM32F407VGT6 | Protected | 76598 | 67056 | PASS | PASS | `69f4f1f9171b` |
| <a id="protected_timing"></a>[protected_timing](../../examples/protected_timing) | STM32F407VGT6 | Protected | 67010 | 100288 | PASS | PASS | `dff273304a0a` |
| <a id="realtime"></a>[realtime](../../examples/realtime) | STM32F407VET6 | Standard | 14233 | 25560 | PASS | PASS | `99cf310b320b` |
| <a id="rust_app"></a>[rust_app](../../examples/rust_app) | STM32F407VGT6 | Standard | 5984 | 6536 | PASS | PASS | `f8c59340245d` |
| <a id="rust_console"></a>[rust_console](../../examples/rust_console) | STM32F407VGT6 | Standard | 35645 | 43512 | PASS | PASS | `3433a3a25ea4` |
| <a id="rust_dynamic"></a>[rust_dynamic](../../examples/rust_dynamic) | STM32F407VGT6 | Standard | 14096 | 11160 | PASS | PASS | `0e7b6eb63c66` |
| <a id="sd_fat"></a>[sd_fat](../../examples/sd_fat) | STM32H743ZIT6 | Standard | 55349 | 50736 | PASS | N/A · SS512 | `1d6a52a35e5f` |
| <a id="sd_read"></a>[sd_read](../../examples/sd_read) | STM32F407VET6 | Standard | 17421 | 21888 | PASS | N/A · SS512 | `783499db1012` |
| <a id="services"></a>[services](../../examples/services) | STM32F407VET6 | Standard | 32989 | 43488 | PASS | PASS | `1b73515ce751` |
| <a id="shell"></a>[shell](../../examples/shell) | STM32F407VGT6 | Standard | 31629 | 43512 | PASS | PASS | `9d28b1d3482b` |
| <a id="stepped_io"></a>[stepped_io](../../examples/stepped_io) | STM32F407VET6 | Standard | 20896 | 11424 | PASS | N/A · SS512 | `7070fc89bf39` |
| <a id="telemetry"></a>[telemetry](../../examples/telemetry) | STM32F407VGT6 | Standard | 63317 | 49952 | PASS | PASS | `e7574ba08ea5` |

## 按 MCU 新建的 25 个无引脚选项

示例命令为 `ss new target/Demo minimal --mcu STM32F407VET6`。每个条目经过独立构建和校验。相同模板名不表示与台架工况相同。单元格为 Flash / RAM 字节数，破折号表示未声明这个选项。

| 模板 | STM32F407VET6 | STM32G474RCT6 | STM32H743ZIT6 | STM32F103C8T6 |
| --- | --- | --- | --- | --- |
| minimal | 2484 / 2704 | 2564 / 2704 | 3040 / 2704 | 2252 / 2704 |
| components | 8648 / 7192 | 8728 / 7192 | 9008 / 7192 | — |
| bus | 9476 / 10520 | 9556 / 10520 | 9792 / 10520 | — |
| mixed | 5828 / 6536 | 5908 / 6536 | 6124 / 6536 | — |
| rust_app | 5984 / 6536 | 6064 / 6536 | 6292 / 6536 | — |
| services | 33001 / 43488 | 33081 / 43488 | 33697 / 43488 | — |
| control_loop | 18493 / 25760 | 18573 / 25760 | 18913 / 25760 | — |
| protected_records | 80118 / 67440 | 80198 / 67440 | 81942 / 67440 | — |

## 交互与制品专项

对照上表的 shell、rust_console、comprehensive 普通 ELF 和 protected_records 仿真 ELF。普通固件接 QEMU UART2，C 控制台 51 次请求、Rust 控制台 54 次、六应用闭环 40 次。另运行 Shell 解析器边界、独立制品 17 项反例和定长消息布局 12 项反例。

[专项记录](../../tests/acceptance/validation/applications.json) · [复跑脚本](../../tests/acceptance/application_suite.py) · [服务指南](../SERVICE_GUIDE.md)
