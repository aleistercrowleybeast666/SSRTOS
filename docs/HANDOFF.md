# SSRTOS 开发交接与离线复核

五站实板采集已结束。公开分发保持 HOLD。

## 试用工程结构与驱动授权

从[图文指南](PROJECT_START.md)选择建项方式。已有完整 Windows 包时，在解压目录运行 `python scripts/prepare-structure.py D:\Projects\MapExamples --verify`。默认生成独立工程，目录须为新位置。优先打开 `PortPair` 看 F407VE 的驱动应用和无设备权限的客户端。`DataChain` 和 `CounterGuard` 分别演示[应用间的连接](APPLICATION_DEVELOPMENT.md)和[宿主的设备权限](DRIVER_PACKAGES.md)。验证仅涉及交叉编译与 CPU 仿真。新包的版本以包内 `manifest.json` 的 `git` 字段为准。

## 历史交付 6e9e42a

该轮的开发包、离线网站和测试工程都从 `6e9e42a` 生成。后续交接提交单独记录验收，不改变制品修订。下面是本机的相对位置。Git 仅保存[脱敏回执](../tests/engineering/preview-6e9e42a.json)和复核工具，没有上传安装器、二进制包或私有台架信息。

| 本机相对位置 | 用途 |
|---|---|
| `dist/portable-6e9e42a/dist/SSStudio.exe` | 已按清单核对的便携版，直接运行 |
| `dist/preview-6e9e42a/` | 未签名的 SSStudio 安装器、Windows ZIP、SDK、示例、VSIX、分发清单及 SHA-256 |
| `dist/projects-6e9e42a/` | 5 个独立 Protected 工程。含工程自己的 SDK 和 CLI |
| `dist/site-6e9e42a/index.html` | 从本地文件直接打开中英文站点。132 项历史判据仍标明各自来源 |
| `dist/review-6e9e42a/README.md` 与 `dist/SSRTOS-6e9e42a-review.zip` | 验收摘要、离线站点、安装与 SDK 布局对照、实板记录及校验表。脱离开发包可阅读 |

开始时打开 `projects-6e9e42a/f407ve`，也可按[快速入门](ALPHA_RELEASE.md#先运行一个工程)另建工程。进入工程目录运行 `.\ss.cmd sdk status`、`.\ss.cmd build`、`.\ss.cmd verify`。编译器、Lean 和 QEMU 使用本机工具链。普通起步工程从内部 Flash 起点链接，**请勿直接覆盖无线 G474 的引导区**。有启动程序时先确认[应用区边界](SAFETY_MANUAL.md#已有启动程序的板卡)。

### 复验结果

- Windows 包内 2,688 项通过清单检查。55 个模板可见，5 个模板经过交叉构建和仿真，Protected 内存示例另触发预期的 4 次故障。隔离安装的 VS Code 扩展和 WebView2 原生自检通过。
- 使用实际安装器在含中文和空格的临时目录核对安装、占用目录拒绝、修改保护、卸载与用户文件保留。没有在用户账户注册永久安装。纯源码包从空 Cargo 缓存重建工具，移走 SDK 后 F407 与 L476 的 Standard 工程仍可离线构建和验证。
- 对照 `5f3646d` 的全表记录，2,442 个目录条目一致。两个版本分别建立 69 个 Standard 和 52 个 Protected 工程，抽取的 70 个条目中对应模板的两份配置一致。
- 该轮 5 个独立工程从中文及空格路径迁移后，均通过 O0、禁 LTO、Lean 配置检查、影响分析和独立制品核查。每例 132 项模型检查，预留 RAM 33,768 字节。下表的 QEMU 指 CPU 代理运行。外设授权均为空，L476 的 IOC 中 USART2 仅作参考。

| 目录 | 目标 | 独立工程 Flash 字节 | 同名共享 SDK Flash 字节 | QEMU |
|---|---|---:|---:|---|
| f407ve | STM32F407VET6 | 57,306 | 56,910 | 3 个节拍 |
| g474re | STM32G474RET6 | 57,386 | 56,990 | 3 个节拍 |
| h743zi | STM32H743ZIT6 | 58,618 | 58,222 | 3 个节拍 |
| g474rc | STM32G474RCT6 | 57,386 | 未对照 | 未运行 |
| l476-ioc | STM32L476RGT6 | 57,350 | 未对照 | 3 个节拍 |

同名对照固定两份配置和 C 应用。三个目标的独立工程均多用 396 字节 Flash，RAM 相同。每份固件含 36 处 Rust 源文件路径。独立布局前缀为 `/project\ssrtos`，共享布局为 `/sdk`，文本长度差合计 396 字节。地址与镜像摘要也有变化。共享布局与[参考组](STM32_REFERENCE.md)匹配，独立布局单独验证。不能只凭配置摘要复用镜像结论，其他模板请读取自己的实际构建报告。

[有线四站](../tests/alpha/PORT_NIGHT.md)、[无线应用观测](../tests/alpha/G474_APPLICATION.md)及[两板片内试验](../tests/alpha/PORT_DEVICES.md)按原固件计入。整包的 `hardware=NOT_RUN` 单独保留。该包旧版第四档仍限三种有实物证据的料号和原测试条件。包的公开限制见[许可证复核](LICENSE_REVIEW.md)。

### 复核交接

第一条命令只读仓库记录，后两条需要本机交付目录。历史包的清单和许可检查请使用 `6e9e42a` 对应的脚本及 Git 记录。校验示例会逐项比对初始配置、应用、已登记的 SDK 文件和编译产物。开发前建议复制示例。修改后请按实际工程重新构建和验证。归档核对不操作探针。

```powershell
python tests/engineering/kit_receipt.py
python tests/engineering/kit_receipt.py --preview dist/preview-6e9e42a --review dist/SSRTOS-6e9e42a-review.zip --projects dist/projects-6e9e42a
python scripts/local_preview.py --check dist/preview-6e9e42a
```

## 历史 Windows 预览

`e5837c7` 的[工程复核记录](../tests/engineering/mode-kit.json)绑定 2,650 项的 Windows 套件。对照 `5f3646d` 的全表建项，2,442 个目录条目未变。另取 70 个条目，两版分别建立 69 个 Standard 和 52 个 Protected 工程，两份主配置摘要一致。此检查仅覆盖这些起步条件。

| 本机相对位置 | 说明 |
|---|---|
| `dist/preview-e5837c7/` | 安装器、便携包、VSIX、SDK、示例和校验文件。安装器未签名 |
| `dist/portable-e5837c7/dist/SSStudio.exe` | 从解压目录直接启动，可用[全系列表](STM32_STARTERS.md)核对后续进展 |
| `dist/projects-e5837c7/g474re/` 与 `g474rc/` | 原生 Protected 两种容量的独立工程，复位 HSI、TIM5 CH1、无用户外设 |
| `dist/projects-e5837c7/l476-ioc/` | IOC 仅作引脚参考，Protected 使用复位时钟和 TIM2 CH1，未授予 USART2 |

从含中文和空格的目录创建，移动工程后只使用内置的 `ssrtos/` 及本机工具链。三个工程已交叉构建和独立复核，RE 与 L476 在 QEMU 上执行至第三次节拍。上述示例按普通起步地址链接，不能用于覆盖带引导程序的板卡。无线台架另见 [G474 应用通道](../tests/alpha/G474_APPLICATION.md)。要重做开发包检查，用下列命令指定待测解压目录、旧版和两个尚不存在的输出位置。

```powershell
python tests/engineering/mode_preview.py --sdk dist/portable-e5837c7 --prior dist/portable-5f3646d --projects dist/replay-projects --out target/mode-replay.json
```

## 交接时的本地交付及复现

以下路径绑定旧修订。当前移植见[三档能力与验证记录和使用条件](PROTECTED_PORTS.md)。旧安装包不含新目录，使用新工具及配套 SDK 后重新评估工程。

受检源码提交为 `4a97636`。其后的交接文档和[验证记录](../tests/engineering/handoff-preview.json)单独提交，不回写进已测归档。预览组件版本为 0.1.0。工程锁中沿用 `v0.1.0-alpha.1` 作为预期发布标识，请用 `origin` 提交号与摘要核对身份。未打标签、签署安装器或对外发布。

| 从仓库根目录查找 | 用途 |
|---|---|
| `dist/preview-4a97636/` | 五件本地预览制品、清单、SHA-256 和便携 ZIP 配套摘要 |
| `dist/portable-4a97636/dist/SSStudio.exe` | 可直接启动的桌面程序，同目录有 CLI 和独立制品检查器 |
| `dist/projects-4a97636/F407_First/` | 内置 SDK 的 Standard 工程，F407VE，构建和 QEMU 线程入口、三个 tick 检查 |
| `dist/projects-4a97636/L476_From_IOC/` | 通用 Standard，IOC 作为参考，构建和 ELF 复核通过，未启用真实外设 |

以上为本机路径，`dist/` 不进 Git。可用 [Windows 本地预览流程](WINDOWS.md#当前工程包)重建。在 SSStudio 中直接打开含 `hardware.toml` 和 `system.toml` 的工程目录。也可从工程目录运行 `./ss.cmd assess`、`./ss.cmd build`、`./ss.cmd verify`。F407 示例还可执行 `./ss.cmd test` 与 `./ss.cmd verify --simulation`。仿真结果只说明代理机上的执行情况。

- 预览 ZIP 清单包含 2,588 个文件。完整独立 SDK 测试覆盖中文和空格目录、Git 复制、移走原安装、63 个锁定包、整体 ARM 扩展编译、两种模式、共享与独立升级、回滚、用户修改保留及 Protected 影响分析。源码包独立测试检查了删除清单、改动第三方声明时的拒绝行为。安装器只在隔离目录静默安装和卸载，未设置系统级关联。安装器未作数字签名。
- 中间包的支持表命令曾误找开发版 CLI，新包已可直接运行。首次整包流程把主机调试环境变量 `CARGO_PROFILE_DEV_DEBUG` 和 `CARGO_PROFILE_TEST_DEBUG` 带入目标检查，被 `SS441` 拒绝。去掉这两个覆盖项，按相同 ZIP 摘要重新检查通过。另一次手工脚本把最小示例与其他示例的输出标记混用，核查原判据后确认 `THREAD 0` 和 `TICKS 3` 均存在。
- 包内工具与开发版工具对三个[时钟样本](../tests/engineering/reset-profiles.json)给出相同的 ELF、BIN 和重装值。另按四种板方声明和未声明默认值各构建一份 H723 镜像，读取 `firmware.bin` 首四字节按小端解释，初始 MSP 均等于 AXI 起址加配置长度。未核实任何一块板的选项字节或启动实况。
- 三份启动样本的 Flash 和 RAM 占用在修复前后均保持一致。H563 为 2,924 和 5,264 字节，U375 为 2,900 和 5,264 字节，H723 为 3,016 和 5,264 字节。样本不能代表完整应用。
- 三个主机工具的 Clippy 扫描无错误，去重后保留 12 处警告。自 `c63043d` 起的差异中只命中 `tools/config/src/vendor.rs` 的一处可省略生命周期。未为清理风格提示改动运行时代码。

### 在本地核对同一套制品

以下命令从含 Git 历史的仓库根目录运行，未使用发布服务或实板。便携包中的 `scripts/release.py --check-installed` 也可以单独使用。若需要从源码回放，使用上方提交号另建干净工作目录，安装与源码回归使用一次性目录。SSStudio 和 CLI 使用的编译器、Lean、QEMU 等工具仍需在本机安装。此处不要求修改系统注册项。

```powershell
$set = "dist/preview-4a97636"
python scripts/local_preview.py --check $set
python dist/portable-4a97636/scripts/release.py --check-installed
python tests/engineering/independent_sdk.py --input dist/portable-4a97636
python tests/engineering/desktop_setup.py "$set/SSRTOS-0.1.0-windows-x64.zip" --setup "$set/SSStudio-Setup-0.1.0-4a97636.exe" --native
# 如已将 STM32CUBEMX_DB 指向本机 db/mcu
python tests/engineering/source_preview.py $set --db $env:STM32CUBEMX_DB
```

版本号只用于选包，实际复核以 Git 修订和各文件摘要为准。安装器未签名，校验和用于检查内容一致性。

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
2. [原生驱动](STM32_DRIVERS.md)只启用已建模的实例和模式，仍有与 HAL 的[能力差距](STM32_VENDOR.md#能力和限制)。[CAN](CAN.md)需要分别看提交、硬件终态和对端收包。原生目录中 197 个料号具有 Protected 适配，其中 184 个能使用当前起步模板。另有 158 个料号的历史逐型号镜像记录。项目还须满足 MPU、预算、权限、证据和最终制品检查。
3. 通用目录有 1,520 条支持 Protected 复位时钟起步，限定为单核运行、静态 MPU 和独占预算比较器。IOC 引脚作为参考，按复位时钟起步。若要直调 HAL/LL，需选本机厂商包、头文件、控制器及单一所有者。参考[七个实际厂商包工程](../tests/engineering/vendor-cubemx-hal-ll.json)。直调不接受 Protected，也不自动迁移初始化、时钟、IRQ、DMA 或恢复语义。数据库、芯片启动条件和板级连线由移植者核实。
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

## 交接时的实板复核清单

后续 F407、H743 与 G474 各站的执行情况分别见[有线台架](../tests/alpha/PORT_NIGHT.md)和[应用通道](../tests/alpha/G474_APPLICATION.md)。下列为交接时在板卡未接入条件下所留的建议。

新 G474 优先确认丝印、启动区、供电、负载隔离、探针绑定和可覆盖扇区。先用有线接口验证适配，不复用旧板标识。其他板卡可用时，核对 G071 的 DAC1、LPTIM1/2 及共享中断，选一块实际通用芯片核对复位、向量、主 RAM 和时基，随后用已知负载检查 HAL 与 LL 的初始化、收发、错误退出和休眠恢复。按新镜像记录读回、配置、观测和失败。保持原板与新镜像结论分开。公开分发前仍需复核 [旧历史中未确认许可的文件](KNOWN_ISSUES.md) 和维护者批准。
