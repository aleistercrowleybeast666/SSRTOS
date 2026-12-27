# STM32 料号与构建记录

按[出厂起步模板](PROTECTED_PORTS.md)归类，无法搭载 22、仅 Standard 716、Standard + Protected 1,704。历史 Protected 实板记录涉及 3 个型号，单独标注。用 `ss stm32 modes --filter G474 --json` 查看具体原因和历史镜像。

选择完整料号，使用 `ss assess --mcu <料号> --json` 预检，再用 `ss assess board.ioc --json` 或 `ss assess . --json` 核对具体工程。使用当前的编译器重新构建并运行 `ss verify .` 后，才有当前工程的制品结论。

当前 Protected 起步镜像见[全系列构建表](STM32_STARTERS.md)和[按型号检索](STM32_MODES.html)。下列原生构建列保留历史批次，零表示当时未收录。两批可能覆盖相同料号，请勿相加。

## 目录、配置、制品与实板

| 层级 | 数量与范围 | 实际能力边界 | 明确不宣称的内容 |
|---|---:|---|---|
| 原生已审阅型号（Tier A） | 215 个订货号 | 内置原生 Rust 外设数据库、引脚复用/DMA/时钟树求解；215 个支持 Standard minimal，197 个具备 Protected 适配条件（184 个支持 Protected 起步模板）；历史 ARM 构建覆盖 215 个 Standard、158 个 Protected | 不等于全型号实板验证；新增驱动与新修订均需按工程重新构建和实板验证 |
| 通用目标（Tier B） | 2,227 条原生目录以外的 Cortex-M 引用 | 2,205 条通过 Standard minimal 静态配置检查，22 条低于 4 KiB 下限 | 其中 1,520 条支持复位时钟下的 Protected CPU、MPU 和预算定时器。无通用外设授权。HAL/LL 仅限 Standard 且需本地包 |
| 代表性离线构建 | 25 个系列的 29 个目标，另有 STM32L476RGT6 IOC 工程 | [通用目标](../tests/engineering/cubemx-universal.json)构建与 ELF 核对，另有 [HAL/LL](../tests/engineering/vendor-cubemx-hal-ll.json) 6 个料号的 7 组本地包工程 | 结果绑定所列目标和制品，未推断全型号可链接或实板通过 |
| 历史真实硬件验证型号 | 3 个参考板型号 | 仅 `STM32F407VET6`、`STM32G474RET6`（原记录按 `STM32G474RCT6` 限容构建）、`STM32H743ZIT6` 留存历史烧录、读回与台架观察记录，严格绑定原始固件与修订 | 不迁移至当前新增驱动、新封装或 Tier B 型号；本轮新增料号实板结论均为 `UNKNOWN` / `NOT RUN` |

- CubeMX DB.6.0.150 [原始目录](../tests/engineering/port-inventory.json)共 2,674 条引用。按 Family 字段汇总，排除 232 条 Cortex-A，余下 2,442 条 Cortex-M 已包含 215 条原生引用。厂商数据库和固件包不随 SDK 分发。
- [启动复核](../tests/engineering/reset-profiles.json)检查 3 个最小工程的配置及启动代码中写入的 SysTick 重装值。[板级假设和迁移说明](STM32_CLOCKS.md#通用-standard-的复位时钟与内存)。
- [离线测试](../tests/engineering/cubemx_universal.py)逐条核对原生 IOC 身份或通用最小模板配置。对 29 个交叉构建样本确认仅改模式字段均会被拒绝，其中 22 个已有独立 Protected 适配， 4 个还验证了更改配置摘要后的 ELF 会被拒绝。通用工程首次建项及适配限制见[交接复核](HANDOFF.md)。
- SDK 内置 215 个已审阅 Tier A 原生 STM32 料号，215 个可选 Standard minimal。197 个具备 Protected 适配条件，184 个可用当前通用或小容量 Protected 起步模板。模板预检不保证任意应用链接成功。
- [按料号明细](stm32-support.json)记录 215 个 Standard 和 158 个 Protected 料号的既有 ARM 构建。每格定位到一个实际制品记录，跨修订计数。新增代码、其他封装和项目均不继承这些制品结论。
- 55 个示例中，14 个模板提供 2,333 个可选的料号组合。其余示例保留固定接线或仿真条件。详见[驱动与 IOC](STM32_DRIVERS.md) 与 [HAL/LL 分层](STM32_VENDOR.md)。

| 原生子系列 | 料号 | Standard 历史构建 | Protected 适配 | Protected 起步 | Protected 历史构建 |
|---|---:|---:|---:|---:|---:|
| C031 | 12 | 12 | 0 | 0 | 0 |
| C071 | 14 | 14 | 14 | 14 | 0 |
| F103 | 6 | 6 | 0 | 0 | 0 |
| F401 | 12 | 12 | 12 | 12 | 12 |
| F405 | 3 | 3 | 3 | 3 | 3 |
| F407 | 6 | 6 | 6 | 6 | 6 |
| F411 | 6 | 6 | 6 | 6 | 6 |
| F415 | 3 | 3 | 3 | 3 | 3 |
| F417 | 6 | 6 | 6 | 6 | 6 |
| G071 | 18 | 18 | 18 | 12 | 0 |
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

以下料号的 32 KiB Flash 放不下当前 O0 的 Protected 起步模板。保留 Standard 和独立项目的实际链接检查。参见 [G4 容量记录](../tests/engineering/g4-ccm.json)和[移植边界](PROTECTED_PORTS.md)。

STM32G071C6T6、STM32G071C6U6、STM32G071G6U6、STM32G071K6T6、STM32G071K6U6、STM32G071R6T6、STM32G431C6T6、STM32G431C6U6、STM32G431K6T6、STM32G431K6U6、STM32G431M6T6、STM32G431R6T6、STM32G431V6T6。

| 历史实物 | 当时的构建配置 | 可核实的最小范围 |
|---|---|---|
| STM32F407VET6 | STM32F407VET6 | [启动与进展](../tests/hardware/results/f407ve-boot.json) |
| STM32G474RET6 | STM32G474RCT6 | [启动与进展](../tests/hardware/results/g474rc-boot.json) |
| STM32H743ZIT6 | STM32H743ZIT6 | [启动与进展](../tests/hardware/results/h743zi-boot.json) |

表内 G474 历史工程按 RC 限制容量，后来确认实物是 RE。沿用[历史说明](KNOWN_ISSUES.md)和[四板复核](acceptance/FIELD_REVIEW.md)。同型号多个实物只计一个料号。另见 [F407 多站](../tests/alpha/PORT_NIGHT.md)和 [G474RE 无线应用](../tests/alpha/G474_APPLICATION.md)记录。

## 证据复核

JSON 中的 `standard_image` 和 `protected_image` 为文件名及结果键。打开 `tests/engineering/<文件名>.json` 的 `results[结果键]` 可查配置摘要、ELF、BIN、Flash、RAM 和证明计数。文件摘要在 `archived_builds`，缺少有效制品记录时保留 null。Protected 记录只计有配置证明的制品。证明计数不代表机器码已形式化证明。

`instances` 为可能的控制器与系统资源清单。共享时钟、复用、预算占用、后端、DMA、权限和应用配置仍会收窄可用范围。RAM 为平台主链接区口径。表中实物仅引用当时的启动和进展，不保证新驱动、时限或产品符合性。

构建主机工具后，执行 `python scripts/stm32_support.py --check` 复核。更新 SDK 时先检查输入证据和差异，再以 `--write` 重建两份文件。
