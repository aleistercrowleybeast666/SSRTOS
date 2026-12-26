# SSRTOS 开发交接与离线复核

2026-12-26 · 接收点 `8f9849f` · 本轮未连接开发板 · 本地工程预览，公开分发保持 HOLD

## 从哪里接手

`c63043d..8f9849f` 中的七个开发提交涉及 IOC、通用 Cortex-M、HAL/LL、G071、驱动生命周期、许可资料和 VS Code。合并点的 [状态记录](STATUS.md) 11i 至 12d、[已知问题](KNOWN_ISSUES.md)、[驱动说明](STM32_VENDOR.md) 和本机 `dist/preview-8f9849f/release.json` 是本轮交接依据。未在合并树中找到单列的交接文档。接收时旧目录的五件制品及清单摘要相符，四个 ZIP 格式的归档（含 VSIX）通过 CRC 检查。旧包只对应合并点。

## 接手后发现的问题

| 范围 | 原始表现 | 处置和复验 |
|---|---|---|
| IOC 评估、预览与创建 | [14 例中 11 例不一致](../tests/engineering/handoff-ioc-before.json)，含冲突的料号、封装、引脚及无法兑现的启用请求 | `12ce0ac` 统一校验和提示，[14 例符合预期](../tests/engineering/handoff-ioc.json)，包括预期拒绝 |
| 通用平台数据和厂商包 | [22 例中 17 例偏离预期](../tests/engineering/target-integrity-before.json)，可混用部分目标参数或指定不存在的实例 | `f21fc3b` 绑定生成参数和本机输入，修正部分 RAM 窗口与向量表约束，[22 例符合预期](../tests/engineering/target-integrity.json) |
| SSStudio | 新通用工程没有原生设备行，无法在 GUI 里创建第一个直调实例 | `3536f07` 增加显式添加和移除，F446 工程已实际预览、应用、交叉构建、复核和撤销。操作见[厂商驱动](STM32_VENDOR.md#在-ssstudio-中接入通用目标) |
| 复位时钟与启动 RAM | [旧版 ELF 检查](../tests/engineering/reset-profiles-before.json)发现 H563、U375 样本写入错误时基，H723 默认栈所在区域依赖未声明的内存划分 | [复验](../tests/engineering/reset-profiles.json)核对重装值 63999、11999、63999，H723 默认 128 KiB。[配置及 ST 依据](STM32_CLOCKS.md#通用-standard-的复位时钟与内存) |
| 独立源码包 | 旧包可离线编译 CLI，但默认 `ss new` 因缺 `_release/manifest.json` 返回 `SS640` | 保留旧包 2,552 份文件逐字节不变，只在临时目录补齐标准分包清单和摘要即可新建。当前预览改用[完整分包流程](WINDOWS.md#当前工程包) |
| 端口变异测试 | F407 中断数量的替换位置不再唯一，原脚本中途退出 | 限定 F407 上下文，63 个源代码和 14 个汇编、链接错误样本均按预期拒绝 |
| 支持数量 | 目录数与原生数重叠，系列统计遗漏原始 Family 分组 | 按[原始目录和构建结果](STM32_SUPPORT.md)生成。另以 24 个错误汇总样本复核，拒绝错误证据 |

原固件与 [Alpha 历史矩阵](acceptance/MATRIX.md)仍绑定其原修订。当前树执行 `scripts/check-alpha.py` 在 `Cargo.lock` 变化处拒绝，未重签旧输入或迁移原实板结论。当前工作区 602 项 Rust 测试、5 个 ARM 构建及 QEMU 运行通过。历史回放保留 298 项通过与 8 项失败。首次 DAC 重放在 Protected 评估时失败，原错误输出不足以确认单一根因。补足诊断并固定源码后 [6 项复跑](../tests/engineering/handoff-dac.json)通过，经过见 [13b 记录](STATUS.md)。

## 当前可用范围

1. 用 `ss assess board.ioc --json` 或 `ss assess . --json` 检查输入。优先选原生适配。DB.6.0.150 的 2,442 条 Cortex-M 引用中，215 条属于原生，2,205 条通过通用最小配置，22 条只有 2 KiB RAM，已拒绝。通用目标中有 [29 个跨 25 个系列的代表构建](../tests/engineering/cubemx-universal.json)。目录识别、配置通过、链接成功、实板运行和 Protected 的保证范围分别判定。
2. [原生驱动](STM32_DRIVERS.md)只启用已建模的实例和模式，仍有与 HAL 的[能力差距](STM32_VENDOR.md#能力和限制)。[CAN](CAN.md)需要分别看提交、硬件终态和对端收包。已有原生适配中，165 个料号有 Protected 适配，158 个有既定起步工程的构建记录。项目还须满足 MPU、预算、权限、证据和最终制品检查。
3. 通用工作流只开放 Standard。IOC 引脚作为参考，按复位时钟起步。若要直调 HAL/LL，需选本机厂商包、头文件、控制器及单一所有者。参考[七个实际厂商包工程](../tests/engineering/vendor-cubemx-hal-ll.json)。直调不接受 Protected，也不自动迁移初始化、时钟、IRQ、DMA 或恢复语义。数据库、芯片启动条件和板级连线由移植者核实。
4. 旧通用工程遇到 `SS203` 或 `target_identity=UNKNOWN` 时，先保留原目录，在新目录按原料号和驱动包生成，复查两份 TOML、内存与自定义应用，再重建和 `ss verify .`。尤其注意 F328、H5、U3、U5、H72x/H73x、H7R/S。摘要用于检测混用，无法代替授权、芯片资料复核或实测。

## 离线复查入口

从仓库根目录在 PowerShell 7 执行。先按[开发者指南](../CONTRIBUTING.md)配置本机缓存。需要 CubeMX 的项目可用 `STM32CUBEMX_DB` 指向 `db/mcu`，厂商用例另需 F1、F4、H7、G0 和 C0 本机包。缺少这些输入时只运行不依赖它们的检查。完整重放前固定源码，避免中途修改被计入 SDK 输入的文件。

```powershell
. ./scripts/env.ps1
cargo build --frozen -p ss-cli -p ss-verify
cargo test --frozen --workspace --all-features
python scripts/stm32_support.py --check
python tests/engineering/support_table.py
python tests/host/port_static.py --rust --cross
python scripts/check-review.py --all-services --assurance
# 以下命令需要上文的 STM32 本机资料
python tests/engineering/handoff_ioc.py
python tests/engineering/target_integrity.py
python tests/engineering/reset_profiles.py
python tests/engineering/cubemx_universal.py
python tests/engineering/vendor_cubemx_hal_ll.py
```

## 下次实板复核清单

本次未执行。等用户确认板卡、供电、引脚和介质范围后，优先核对 G071 的 DAC1、LPTIM1/2 及共享中断，选一块实际通用芯片核对复位、向量、主 RAM 和时基，随后用已知负载检查 HAL 与 LL 的初始化、收发、错误退出和休眠恢复。按新镜像记录读回、配置、观测和失败。保持原板与新镜像结论分开。公开分发前仍需复核 [旧历史中未确认许可的文件](KNOWN_ISSUES.md) 和维护者批准。
