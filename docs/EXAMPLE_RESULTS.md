# 示例构建与仿真历史记录

[当前模板入口](../examples/README.md)给出使用说明与现行命令。下表固定在两次历史归档，不随新模板或当前配置变化。当前版本的构建、仿真、硬件状态须单独核查。

- `c29f7e7` 提交的[历史矩阵](../tests/performance/results/examples.json)包含 43 个工程和 82 份记录。`9dd7a50` 提交的[更新子集](../tests/assurance/results/examples.json)只替换下表标注的 6 个工程，共 12 份记录。提交号定位归档，不能据此断言构建时源码版本。
- 合并后包含 42 份目标镜像和 40 份仿真镜像。Flash 按目标镜像实际编程字节计，RAM 包含预留区。各数字包含当时的应用开销。`amp` 只有双核仿真，三个实物模板没有仿真镜像。
- 仿真列按当时配置标明 29 个自检的预期异常数。记录保存镜像摘要、目标和尺寸，无法离线重放当时的运行轨迹。
- 旧版 Protected 开发镜像使用 `--protected-dev` 和 `PROTECTED_DEV_UNVERIFIED`。该标记仅用于解读历史记录。当前由 `system.toml` 选择运行模式，使用 `ss build` 与 `ss verify`，制品复核和[台架记录](TEST_REPORT.md)分别报告。

|示例|归档提交|历史模式|当时目标|Flash B|RAM B|仿真条件|
|---|---|---|---|---:|---:|---|
|amp|c29f7e7|Standard 实验|QEMU_RV32_VIRT|—|—|平台仿真|
|benchmark|c29f7e7|Standard|STM32F407VGT6|24,513|61,048|预期 · 0 异常|
|blocks|c29f7e7|Standard|STM32F407VET6|21,637|25,456|预期 · 0 异常|
|bus|c29f7e7|Standard|STM32F407VGT6|9,440|10,520|预期 · 0 异常|
|c_app|c29f7e7|Standard|STM32F407VGT6|6,620|6,584|预期 · 0 异常|
|components|c29f7e7|Standard|STM32F407VGT6|8,624|7,192|预期 · 0 异常|
|comprehensive|c29f7e7|Standard|STM32F407VGT6|34,529|78,208|预期 · 1 异常|
|control_loop|c29f7e7|Standard|STM32F407VET6|17,349|25,720|预期 · 0 异常|
|driver|9dd7a50|Standard|STM32F407VGT6|12,709|25,384|启动|
|dynamic|9dd7a50|Standard|STM32F407VGT6|12,448|8,344|预期 · 0 异常|
|esp32c3|c29f7e7|Standard 实验|ESP32C3|11,584|32,944|平台仿真|
|esp32s3|c29f7e7|Standard 实验|ESP32S3|22,176|77,120|平台仿真|
|events|c29f7e7|Standard|STM32F407VET6|10,676|9,264|预期 · 0 异常|
|f103|c29f7e7|Standard|STM32F103C8T6|2,252|2,704|启动|
|f103_adc|c29f7e7|Standard|STM32F103C8T6|3,264|5,568|需实物|
|firmware_check|c29f7e7|Standard|STM32F407VET6|71,485|49,936|预期 · 0 异常|
|frames|c29f7e7|Standard|STM32F407VET6|13,756|8,760|预期 · 0 异常|
|g474|c29f7e7|Standard|STM32G474RET6|2,476|5,264|启动|
|h743|c29f7e7|Standard|STM32H743ZIT6|3,152|5,264|启动|
|incremental|c29f7e7|Protected 开发|STM32F407VGT6|58,633|66,720|启动|
|ipc|9dd7a50|Standard|STM32F407VGT6|9,900|7,664|预期 · 0 异常|
|m0|c29f7e7|Standard|QEMU_NRF51|3,632|6,584|预期 · 0 异常|
|m0plus|c29f7e7|Standard|ARM_M0PLUS_REF|5,572|6,608|预期 · 0 异常|
|m33|c29f7e7|Standard|QEMU_AN505|4,236|6,584|预期 · 0 异常|
|minimal|c29f7e7|Standard|STM32F407VGT6|2,484|2,704|启动|
|minimal_led|c29f7e7|Standard|STM32F407VGT6|3,308|5,288|启动|
|mixed|c29f7e7|Standard|STM32F407VGT6|5,804|6,536|预期 · 0 异常|
|observer|c29f7e7|Standard|STM32F407VET6|16,625|38,816|预期 · 0 异常|
|partition|c29f7e7|Standard|STM32F407VET6|14,709|62,544|预期 · 0 异常|
|protected_access|c29f7e7|Protected 开发|STM32F407VGT6|58,789|66,856|预期 · 1 异常|
|protected_device|c29f7e7|Protected 开发|STM32F407VGT6|78,061|66,744|预期 · 1 异常|
|protected_memory|c29f7e7|Protected 开发|STM32F407VGT6|61,617|116,224|预期 · 4 异常|
|protected_recovery|c29f7e7|Protected 开发|STM32F407VGT6|69,645|66,792|预期 · 3 异常|
|protected_timing|c29f7e7|Protected 开发|STM32F407VGT6|58,725|99,856|预期 · 0 异常|
|realtime|c29f7e7|Standard|STM32F407VET6|13,481|25,536|预期 · 0 异常|
|rust_app|c29f7e7|Standard|STM32F407VGT6|5,960|6,536|预期 · 0 异常|
|rust_console|c29f7e7|Standard|STM32F407VGT6|34,265|43,472|预期 · 0 异常|
|rust_dynamic|9dd7a50|Standard|STM32F407VGT6|14,072|11,160|预期 · 0 异常|
|sd_fat|c29f7e7|Standard|STM32H743ZIT6|54,549|50,720|需实物|
|sd_read|c29f7e7|Standard|STM32F407VET6|16,429|21,872|需实物|
|services|c29f7e7|Standard|STM32F407VET6|31,697|43,448|预期 · 0 异常|
|shell|9dd7a50|Standard|STM32F407VGT6|30,257|43,472|启动|
|telemetry|9dd7a50|Standard|STM32F407VGT6|62,549|49,936|预期 · 0 异常|

## 复核

执行 `python tests/performance/example_report.py --check` 离线核对两批固定 JSON 的 SHA-256、记录结构与此表，同时单独检查当前模板索引、模式和目标。无需 Git、工具链或旧制品。仅在保存有旧版 `.ss` 目录时使用 `--subset-local` 比对第二批制品，或使用 `--local` 比对表中两批制品。不同工具链或目录构建的摘要可能不同。

重新构建全部示例可运行 `python tests/host/all_examples.py`，默认结果另存至 `target/acceptance/examples.json`。该操作需要各目标工具链且会重建示例的 `.ss` 目录。快速检查可只指定 `minimal control_loop services`。
