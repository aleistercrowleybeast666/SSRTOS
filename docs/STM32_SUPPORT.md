# STM32 料号与构建记录

选择完整料号，使用 `ss assess --mcu <料号> --json` 预检，再用 `ss assess board.ioc --json` 或 `ss assess . --json` 核对具体工程。使用当前的编译器重新构建并运行 `ss verify .` 后，才有当前工程的制品结论。

## 四级支持口径（严格区分，互不混同）

| 层级 | 数量与范围 | 实际能力边界 | 明确不宣称的内容 |
|---|---:|---|---|
| 原生已审阅型号（Tier A） | 215 个订货号 | 内置原生 Rust 外设数据库、引脚复用/DMA/时钟树求解；215 个支持 Standard minimal，165 个具备 Protected 适配条件（158 个支持 Protected 起步模板）；历史 ARM 构建覆盖 215 个 Standard、158 个 Protected | 不等于全型号实板验证；新增驱动与新修订均需按工程重新构建和实板验证 |
| 可解析 CubeMX Cortex-M 型号（Tier B） | 2,442 个 Cortex-M MCU（23 个系列） | 基于本机 CubeMX DB.6.0.150（2,674 项目录，显式拒绝 232 颗 Cortex-A `STM32MP1/MP2`）生成项目内自包含 `[target]` 配置；提供 flat Standard 复位时钟启动 + 本地 STM32Cube HAL/LL 直接扩展及 Mixed Rust+C 工作流 | 无内置原生外设数据库；**拒绝 Protected（SS407）**；不分发 ST 数据库或固件包；元数据解析不等于全型号编译或实测支持 |
| 代表性跨系列离线验证构建 | 25 个跨系列构建 + 7 组实包 HAL/LL 构建 | [cubemx_universal.py](../tests/engineering/cubemx_universal.py) 覆盖全部 23 个 Cortex-M 系列（M0/M0+/M3/M4/M7-SP/M7-DP/M33/M55）真实 ARM 交叉编译与 `ss verify`；[vendor_cubemx_hal_ll.py](../tests/engineering/vendor_cubemx_hal_ll.py) 使用本机 ST Cube 包验证 HAL/LL、纯 LL 与 Mixed Rust+C 构建及越权符号拒绝 | 仅证明静态配置与离线 ELF 一致性，不代表 2,442 个型号均已完成编译或硬件验证 |
| 历史真实硬件验证型号 | 3 个参考板型号 | 仅 `STM32F407VET6`、`STM32G474RET6`（原记录按 `STM32G474RCT6` 限容构建）、`STM32H743ZIT6` 留存历史烧录、读回与台架观察记录，严格绑定原始固件与修订 | 不迁移至当前新增驱动、新封装或 Tier B 型号；本轮新增料号实板结论均为 `UNKNOWN` / `NOT RUN` |

- 本机 CubeMX DB.6.0.150 的[目录抽样](../tests/engineering/port-inventory.json)有 2,674 个产品引用和 2,016 个 XML 分组。只计目录识别。厂商数据库不随软件分发。
- SDK 内置 215 个已审阅 Tier A 原生 STM32 料号，215 个可选 Standard minimal。165 个具备 Protected 适配条件，158 个可用当前通用或小容量 Protected 起步模板。模板预检不保证任意应用链接成功。
- [按料号明细](stm32-support.json)记录 215 个 Standard 和 158 个 Protected 料号的既有 ARM 构建。每格定位到一个实际制品记录，跨修订计数。新增代码、其他封装和项目均不继承这些制品结论。
- 55 个示例中，14 个模板提供 2,289 个可选的料号组合。其余示例保留固定接线或仿真条件。详见[驱动与 IOC](STM32_DRIVERS.md) 与 [HAL/LL 分层](STM32_VENDOR.md)。

| 子系列 | 料号 | Standard 构建 | Protected 适配 | Protected 起步 | Protected 构建 |
|---|---:|---:|---:|---:|---:|
| C031 | 12 | 12 | 0 | 0 | 0 |
| C071 | 14 | 14 | 0 | 0 | 0 |
| F103 | 6 | 6 | 0 | 0 | 0 |
| F401 | 12 | 12 | 12 | 12 | 12 |
| F405 | 3 | 3 | 3 | 3 | 3 |
| F407 | 6 | 6 | 6 | 6 | 6 |
| F411 | 6 | 6 | 6 | 6 | 6 |
| F415 | 3 | 3 | 3 | 3 | 3 |
| F417 | 6 | 6 | 6 | 6 | 6 |
| G071 | 18 | 18 | 0 | 0 | 0 |
| G431 | 21 | 21 | 21 | 14 | 14 |
| G441 | 7 | 7 | 7 | 7 | 7 |
| G471 | 12 | 12 | 12 | 12 | 12 |
| G473 | 18 | 18 | 18 | 18 | 18 |
| G474 | 18 | 18 | 18 | 18 | 18 |
| G483 | 6 | 6 | 6 | 6 | 6 |
| G484 | 6 | 6 | 6 | 6 | 6 |
| G491 | 12 | 12 | 12 | 12 | 12 |
| G4A1 | 6 | 6 | 6 | 6 | 6 |
| H742 | 8 | 8 | 8 | 8 | 8 |
| H743 | 8 | 8 | 8 | 8 | 8 |
| H750 | 3 | 3 | 3 | 3 | 3 |
| H753 | 4 | 4 | 4 | 4 | 4 |

## 保护与实物范围

以下料号的 32 KiB Flash 放不下当前 O0 的 Protected 起步模板。保留 Standard 和独立项目的实际链接检查。参见[容量不足记录](../tests/engineering/g4-ccm.json)。

STM32G431C6T6、STM32G431C6U6、STM32G431K6T6、STM32G431K6U6、STM32G431M6T6、STM32G431R6T6、STM32G431V6T6。

| 历史实物 | 当时的构建配置 | 可核实的最小范围 |
|---|---|---|
| STM32F407VET6 | STM32F407VET6 | [启动与进展](../tests/hardware/results/f407ve-boot.json) |
| STM32G474RET6 | STM32G474RCT6 | [启动与进展](../tests/hardware/results/g474rc-boot.json) |
| STM32H743ZIT6 | STM32H743ZIT6 | [启动与进展](../tests/hardware/results/h743zi-boot.json) |

G474 的工程按 RC 限制容量，后来确认实物是 RE。沿用[历史说明](KNOWN_ISSUES.md)和[四板复核](acceptance/FIELD_REVIEW.md)。同型号多个实物只计一个料号。本轮不增加实物通过数。

## 证据复核

JSON 中的 `standard_image` 和 `protected_image` 为文件名及结果键。打开 `tests/engineering/<文件名>.json` 的 `results[结果键]` 可查配置摘要、ELF、BIN、Flash、RAM 和证明计数。文件摘要在 `archived_builds`，缺少有效制品记录时保留 null。Protected 记录只计有配置证明的制品。证明计数不代表机器码已形式化证明。

`instances` 为可能的控制器与系统资源清单。共享时钟、复用、预算占用、后端、DMA、权限和应用配置仍会收窄可用范围。RAM 为平台主链接区口径。表中实物仅引用当时的启动和进展，不保证新驱动、时限或产品符合性。

构建主机工具后，执行 `python scripts/stm32_support.py --check` 复核。更新 SDK 时先检查输入证据和差异，再以 `--write` 重建两份文件。
