# 示例构建与仿真清单

[模板入口](../examples/README.md)共 43 个工程，已核对 42 份目标镜像和 40 份仿真镜像。后者有 29 个带 `[self_test]` 的结束条件。[原始记录](../tests/performance/results/examples.json)保留每份 ELF 与 BIN 的 SHA-256 和对应的镜像检查结果。

- 两列字节数只列目标镜像，含应用和启动代码。Flash 按实际编程字节计，RAM 包含预留区。`amp` 只有双核仿真。
- 自检要求固件返回零且异常次数符合预期。启动仅检查程序开始执行和节拍推进。平台仿真按各实验端口的结束条件执行。需实物的三项检查了仿真拒绝码 `SS512`。
- Protected 开发镜像使用 `--protected-dev`，全部标记 `PROTECTED_DEV_UNVERIFIED`。本表没有硬件验收或正式验证结论。[台架记录](TEST_REPORT.md)使用实板配置，芯片、引脚和测量代码可能与模板不同。

|示例|模式|模板目标|Flash B|RAM B|仿真|
|---|---|---|---:|---:|---|
|[amp](../examples/amp)|Standard 实验|QEMU_RV32_VIRT|—|—|平台仿真|
|[benchmark](../examples/benchmark/README.md)|Standard|STM32F407VGT6|24,513|61,048|自检 · 0 异常|
|[blocks](../examples/blocks/README.md)|Standard|STM32F407VET6|21,637|25,456|自检 · 0 异常|
|[bus](../examples/bus)|Standard|STM32F407VGT6|9,440|10,520|自检 · 0 异常|
|[c_app](../examples/c_app)|Standard|STM32F407VGT6|6,620|6,584|自检 · 0 异常|
|[components](../examples/components)|Standard|STM32F407VGT6|8,624|7,192|自检 · 0 异常|
|[comprehensive](../examples/comprehensive/README.md)|Standard|STM32F407VGT6|34,529|78,208|自检 · 1 异常|
|[control_loop](../examples/control_loop/README.md)|Standard|STM32F407VET6|17,349|25,720|自检 · 0 异常|
|[driver](../examples/driver)|Standard|STM32F407VGT6|4,480|5,552|启动|
|[dynamic](../examples/dynamic)|Standard|STM32F407VGT6|12,452|8,344|自检 · 0 异常|
|[esp32c3](../examples/esp32c3)|Standard 实验|ESP32C3|11,584|32,944|平台仿真|
|[esp32s3](../examples/esp32s3)|Standard 实验|ESP32S3|22,176|77,120|平台仿真|
|[events](../examples/events/README.md)|Standard|STM32F407VET6|10,676|9,264|自检 · 0 异常|
|[f103](../examples/f103)|Standard|STM32F103C8T6|2,252|2,704|启动|
|[f103_adc](../examples/f103_adc/README.md)|Standard|STM32F103C8T6|3,264|5,568|需实物|
|[firmware_check](../examples/firmware_check/README.md)|Standard|STM32F407VET6|71,485|49,936|自检 · 0 异常|
|[frames](../examples/frames/README.md)|Standard|STM32F407VET6|13,756|8,760|自检 · 0 异常|
|[g474](../examples/g474)|Standard|STM32G474RET6|2,476|5,264|启动|
|[h743](../examples/h743)|Standard|STM32H743ZIT6|3,152|5,264|启动|
|[incremental](../examples/incremental/README.md)|Protected 开发|STM32F407VGT6|58,633|66,720|启动|
|[ipc](../examples/ipc)|Standard|STM32F407VGT6|9,992|7,664|自检 · 0 异常|
|[m0](../examples/m0)|Standard|QEMU_NRF51|3,632|6,584|自检 · 0 异常|
|[m0plus](../examples/m0plus)|Standard|ARM_M0PLUS_REF|5,572|6,608|自检 · 0 异常|
|[m33](../examples/m33)|Standard|QEMU_AN505|4,236|6,584|自检 · 0 异常|
|[minimal](../examples/minimal)|Standard|STM32F407VGT6|2,484|2,704|启动|
|[minimal_led](../examples/minimal_led)|Standard|STM32F407VGT6|3,308|5,288|启动|
|[mixed](../examples/mixed)|Standard|STM32F407VGT6|5,804|6,536|自检 · 0 异常|
|[observer](../examples/observer/README.md)|Standard|STM32F407VET6|16,625|38,816|自检 · 0 异常|
|[partition](../examples/partition/README.md)|Standard|STM32F407VET6|14,709|62,544|自检 · 0 异常|
|[protected_access](../examples/protected_access/README.md)|Protected 开发|STM32F407VGT6|58,789|66,856|自检 · 1 异常|
|[protected_device](../examples/protected_device)|Protected 开发|STM32F407VGT6|78,061|66,744|自检 · 1 异常|
|[protected_memory](../examples/protected_memory)|Protected 开发|STM32F407VGT6|61,617|116,224|自检 · 4 异常|
|[protected_recovery](../examples/protected_recovery)|Protected 开发|STM32F407VGT6|69,645|66,792|自检 · 3 异常|
|[protected_timing](../examples/protected_timing)|Protected 开发|STM32F407VGT6|58,725|99,856|自检 · 0 异常|
|[realtime](../examples/realtime)|Standard|STM32F407VET6|13,481|25,536|自检 · 0 异常|
|[rust_app](../examples/rust_app)|Standard|STM32F407VGT6|5,960|6,536|自检 · 0 异常|
|[rust_console](../examples/rust_console/README.md)|Standard|STM32F407VGT6|34,265|43,472|自检 · 0 异常|
|[rust_dynamic](../examples/rust_dynamic/README.md)|Standard|STM32F407VGT6|14,072|11,160|自检 · 0 异常|
|[sd_fat](../examples/sd_fat/README.md)|Standard|STM32H743ZIT6|54,549|50,720|需实物|
|[sd_read](../examples/sd_read/README.md)|Standard|STM32F407VET6|16,429|21,872|需实物|
|[services](../examples/services/README.md)|Standard|STM32F407VET6|31,697|43,448|自检 · 0 异常|
|[shell](../examples/shell)|Standard|STM32F407VGT6|30,257|43,472|启动|
|[telemetry](../examples/telemetry/README.md)|Standard|STM32F407VGT6|62,553|49,936|自检 · 0 异常|

## 复核

在工程根目录执行 `python tests/performance/example_report.py --check` 即可离线比对清单、示例配置和索引。附加 `--local` 还要求保留生成该归档时的全部 `.ss` 目录，逐一重算 ELF、BIN 摘要，核对报告和自检结果。不同工具链或目录构建的摘要可能不同。

重新构建全部示例可运行 `python tests/host/all_examples.py`，默认结果另存至 `target/acceptance/examples.json`。该操作需要各目标工具链且会重建示例的 `.ss` 目录。快速检查可只指定 `minimal control_loop services`。
