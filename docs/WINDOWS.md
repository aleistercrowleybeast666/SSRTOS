# Windows x64 工程包

当前移植分支请先看[工程预览](#当前工程包)与[交接复核](HANDOFF.md)。历史 Alpha 分包、证据和命令只适用于各自的提交。

## SSStudio 便携版

1. 完整解压 `SSStudio-Portable-…-windows-x64.zip` 到短路径，例如 `D:\Tools`。保留 `SSStudio.exe` 与同级 `sdk` 目录。程序需要 Windows x64、.NET Framework 4.8 和 WebView2 Runtime。直接双击程序即可，无需运行安装器或配置 PATH。
2. 把工程目录、`.ssrtos`、`system.toml` 或 `hardware.toml` 拖到程序图标上。想直接双击工程文件，可运行一次 `Associate.cmd`。新建工程自动带有 `工程名.ssrtos`。旧工程可用「TOML → 生成 .ssrtos」补建。
3. 默认显示工程结构。要编译、仿真或验证，请按下文配置工具链。命令行工作目录为 `sdk`，内含 `dist\ss.exe` 和 `scripts\env.ps1`。许可及第三方声明也保留在该目录。

工程入口不记录路径。移动工程只需整目录复制。移动便携软件后，在新位置重新运行 `Associate.cmd`。文件关联只作用于当前账户的 `.ssrtos`。已有其他默认应用时会拒绝覆盖，请在 Windows 的「默认应用」中自行选择。在便携目录的 PowerShell 中可以执行以下操作。

```powershell
# 为本账户关联双击操作，等效于 Associate.cmd
.\SSStudio.exe --associate
# 为旧工程补建入口，已有合法入口时沿用
.\sdk\dist\ss.exe entry D:\Projects\SensorNode
# 无窗口检查
& .\SSStudio.exe --check-project D:\Projects\SensorNode\SensorNode.ssrtos | Out-String
# 仅在要解除当前便携版关联时执行下一行
# .\SSStudio.exe --unassociate
```

独立工程请在工程根目录用 `.\ss.cmd build`、`.\ss.cmd verify`。这个入口优先选用工程内固定版本的 SDK。如果直接运行 `ss.exe` 并显式设置了不存在的 `SSRTOS_SDK`，CLI 会报 `SS001`。请核对该环境变量或在当前终端取消设置。

确认已解除关联后可删除便携目录。用户工程、工具链及用户缓存独立保留。未关联也能拖放打开。请只打开可信来源的工程。

## v0.1.0-alpha.1 选择和核对

首次试用只需要 **windows-x64**。这是含 SDK 的便携开发包。环境要求见[依赖和使用范围](#依赖和使用范围)。解压到短路径。按自己的安装位置设置 `SS_TOOLS`，也可以直接使用 PATH。首次使用可从 [Alpha 的三步示例](ALPHA_RELEASE.md#先运行一个工程)开始。

| 包名后缀 | 用途 | 打开位置 |
|---|---|---|
| `windows-x64.zip` | 新建、编译、仿真、检查、调试和烧录，含 SDK 源码、CLI、SSStudio 和 VSIX | `SSRTOS-0.1.0-windows-x64` 目录，先执行下方清单核对 |
| `sdk.zip` | 从源码构建和二次开发，同修订源码和依赖声明，不含编译器和预编译工具 | `README.md` 与 `docs/QUICKSTART.en.md` |
| `examples.zip` | 浏览或复制模板，不需要重复安装 | `examples/README.md`。构建时使用同一 Git 的完整 SDK，文档交叉引用按完整目录解析 |
| `verification.zip` | 阅读报告、原始记录和未签署复核表 | `docs/ALPHA_RELEASE.md`、`docs/acceptance/CURRENT.html` 与 `review/README.txt`。从完整 SDK 复验 |

四个文件名的共同前缀为 `SSRTOS-v0.1.0-alpha.1-`。外层 `release.json` 记录发布身份，`SHA256SUMS.txt` 覆盖该清单和四包。先从可信来源核对 Git 和 SHA-256，来源不明的文件不要执行。保留旧工具版本 0.1.0 和内部目录，外层版本区分预览迭代。其他三个包的 `_release` 目录提供分包身份和文件校验。所有包均为[本地候选](LICENSE_REVIEW.md)。

外层 `release.json` 的 `evidence` 按仓库相对路径列出当前判据、已替代记录、Alpha 原始数据及主要报告的文件长度和 SHA-256。按 [验收矩阵](acceptance/MATRIX.md) 的编号查记录，在验证包中核对相应文件。构建下载页时也会核对页面数据源与清单。文件相符只说明两处使用了同一版本，历史结论仍受其原始条件限制。

```powershell
# 只取一份时，先与单独取得的摘要比对
Get-FileHash -Algorithm SHA256 .\SSRTOS-v0.1.0-alpha.1-windows-x64.zip
# 在含 manifest.json 的安装目录
python scripts/release.py --check-installed
python scripts/check-alpha.py
# 四份齐全时，将最后一个参数换成包含四个 ZIP 和两个清单的目录
python scripts/alpha_release.py --verify 'D:\Releases\v0.1.0-alpha.1'
```

`check-alpha.py` 重读当前记录并运行拒绝测试，不会打开探针。加 `--host` 需要配置开发工具、CLI 和源码扫描依赖。单个文件或目录缺失时应保留完整错误，换用同一版本的原包恢复。升级时解压到新的空目录，自建工程与安装目录分开。

## 从源码包开始

用 PowerShell 7 进入完整的 `sdk.zip` 解压根目录。自备 Python、Rust、Cargo、主机链接器和目标工具链。参考 Windows GNU 主机使用 Rust 1.90.0。安装 Rust 和 Cargo 缓存时也要选择主机链接器能读取的路径。下载依赖或首次安装目标库需提前准备网络或离线缓存。预编译 Windows 套件请跳过这一步。

```powershell
. .\scripts\env.ps1
rustup target add thumbv7em-none-eabihf
python scripts/build-cli.py
ss doctor
```

命令构建 `ss-cli` 与 `ss-verify`，输出到 `target/debug`。普通 ASCII 路径等价于显式指定输出位置的 `cargo build --locked -p ss-cli -p ss-verify`。随后按[入门步骤](ALPHA_RELEASE.md#先运行一个工程)创建工程。只加载同一套 SDK 的环境脚本。

在预检包 `1f286d8` 复现过 Windows GNU 链接失败。SDK 父目录含中文时，构建 `serde_derive` 的 ld 报多个中间文件 `Invalid argument`。源码没有缺失。脚本在 Windows 非 ASCII 目录自动将主机编译输出移入临时 ASCII 路径，成功后仅把两个可执行文件装回 SDK。临时路径本身含中文时，指定已存在的可写目录，例如 `python scripts/build-cli.py --work-root D:\Build`。这个措施只处理主机编译输出，不保证所有第三方工具都支持 Unicode。

## 当前工程包

`-LocalPreview` 还在 `target/local-preview-<短提交号>/portable` 生成便携 ZIP 和 SHA-256 摘要。它使用同批已校验的完整 Windows SDK，逐文件对照，包括源码、原始清单、许可与第三方声明。构建期间的关联测试只用临时测试键，不修改默认程序。`tests/engineering/project_open.py` 在中文空格路径下检查程序入口、CLI 和结构页数据，无需启动窗口。在配好工具链的主机上，可用 `python tests/engineering/project_open.py --archive <Windows-SDK.zip> --portable <SSStudio-Portable.zip> --build` 额外复验迁移后的独立工程编译与制品。此附加包独立于历史 Alpha 的发布清单。

在仓库根目录用 PowerShell 7 执行以下命令。构建需要干净的 Git 修订、[工具链及第三方依赖](DEPENDENCIES.md)及前端构建依赖。请选用全新目标目录。工程预览将 Windows 便携包、安装器、VSIX、SDK 源码包和示例包写入 `dist/preview-<短提交号>`，不改旧包。已有同名目录时，可用 `python scripts/local_preview.py --archive <新生成的Windows包> --out <另一新目录>` 单独分包。手动检查历史包时使用包的提交号。

```powershell
./scripts/build-release.ps1 -LocalPreview -VSCode
$preview = "dist/preview-$(git rev-parse --short=7 HEAD)"
python scripts/local_preview.py --check $preview
python tests/engineering/source_preview.py $preview
```

`-LocalPreview` 核对当前源码、许可与移植证据，保留 `HOLD`。不带此参数的 Alpha 路径仍会核对冻结的历史输入。源码包完整解压后必须保留 `_release/manifest.json` 和本地依赖目录，否则默认复制源码的工程无法生成。源码包测试额外传入 `--db <CubeMX的db/mcu目录>` 可验证通用 L476 工程。

拿到单份 `SSRTOS-0.1.0-windows-x64.zip` 时先核对提供方的 SHA-256 和 Git 版本，完整解压后在含 `manifest.json` 的根目录执行以下命令。套件内的 CLI 与 VSIX 使用相同的平台和配置后端。编译器、QEMU 和 Lean 仍使用独立安装的工具链。

```powershell
python scripts/release.py --check-installed
python scripts/stm32_support.py --check
. ./scripts/env.ps1
ss doctor
```

打开 `dist/SSStudio.exe`，或从 VS Code 安装 `dist/ssrtos-0.1.0.vsix`。按[工程开发教程](APPLICATION_DEVELOPMENT.md)创建自己的工程，实际构建和核对后再决定是否烧录。在浏览器中打开解压目录的[离线验收页](acceptance/CURRENT.html)可按场景查看适用范围，或查阅[当前矩阵](acceptance/MATRIX.md)。请勿将上版套件中的 HEX、BIN 或验证记录混入当前工程。

## 准备参考工程

在解压后的 SDK 根目录或已构建 `ss`、`ss-verify` 的源码根目录运行下列命令。使用新的输出目录，脚本拒绝覆盖已有目录。此步骤不会连接探针或串口。

```powershell
. .\scripts\env.ps1
python scripts/prepare-examples.py 'D:\Projects\ThreeBoards'
```

打开输出目录的 `START.html`。点击工程可查看 Flash、RAM、配置、命令和构建报告。`PROJECTS.json` 供自动化读取，存放每个工况的制品和参考比对状态。模板及支持的 `--only` 参数如下。

| 参数 | 模式 | 示例 |
| --- | --- | --- |
| `f407ve-multiboard`、`g474rc-multiboard`、`h743zi-multiboard` | Protected | [相同应用、不同芯片](../examples/multiboard_demo/README.md)，不接外部设备 |
| `f407ve-display_demo` | Standard | [F407 屏幕](../examples/display_demo/README.md)，上电后低亮显示一次并关屏 |
| `h743zi-storage_demo` | Standard | [H743 外置 Flash](../examples/storage_demo/README.md)，只读识别 |

默认准备全部五项。只准备一个工程可加 `--only g474rc-multiboard`。重复使用 `--only` 可选择多个工况。先看代码时可加 `--sources-only` 跳过编译。此时配置已校验，制品和比对结果均为 UNKNOWN。脚本按工程与 SDK 的位置更新副本中的说明链接。直接使用 `ss new` 时，跨目录资料可从 SDK 内的 `examples/<模板名>/README.md` 打开。

默认流程调用 CLI 构建目标固件、独立核验并按[三板制品表](acceptance/BOARD_CHANGES.md)核对参考记录。工具、参数顺序、镜像等不匹配时停止并保留输出供诊断。可继续按[开发教程](APPLICATION_DEVELOPMENT.md)编辑和构建自己的项目。匹配参考工程只用于复用已有记录。它不会限制日常开发，也不会产生新台架数据。页面为生成时快照，移动或修改工程后需重新构建和比对。

## 历史 R1 一次解压 SDK 和三板示例

若文件名为 `SSRTOS-0.1.0-R1-windows-x64.zip`，核对来源及 SHA-256 后完整解压，先打开顶层的 `START.html`。它从本地文件显示两类验收、实板链接、芯片与工程选择、资源占用以及 PowerShell 命令。可直接打开 `SSRTOS-0.1.0-windows-x64\dist\SSStudio.exe`，再选择页面推荐的工程目录。编译器、调试器、仿真器和 Lean 仍用本机工具。

用 Python 3.11 或更新版本在便携包顶层执行 `python check-files.py`。这只检查清单内的内容，允许开发过程中另存新文件。修改过自带示例时应看到对应的差异。建议把要改的项目复制到单独的开发目录。`PORTABLE.json` 对应三个原始 ZIP 的文件摘要、SDK 提交、工程和台架归属。同源清单只能核对完整性，不能独立保证来源。

下面的命令在尚不存在的 `OriginalKits` 目录重建三份原始 ZIP 及摘要。需要同样的压缩实现，具体版本见 `PORTABLE.json`。若字节不同会停止。只用示例时不需要该步骤。

```powershell
python check-files.py --archives OriginalKits
```

以下 SDK 命令从子目录 `SSRTOS-0.1.0-windows-x64` 执行。若拿到的是三个分开的压缩包，可直接使用下面的说明。

## 从解压目录开始

确认 ZIP 来源并核对独立保存的 SHA-256 后，解压到 D 盘短路径。要离线检查包内文件和历史记录，在解压根目录用 Python 3.11 或更高版本运行以下命令。无需连接开发板、安装编译器或保留 Git 历史。

```powershell
python scripts/release.py --check-installed
python scripts/check-review.py --records-only --assurance
```

第一条按 `manifest.json` 复核版本、文件摘要和打包清单，只覆盖清单中列出的文件。它不能独立验证来源。第二条核对[示例历史](EXAMPLE_RESULTS.md)、[台架检查点](../tests/acceptance/README.md)和 A26 历史结果。重放 PASS 表示保存的记录符合原判据和索引，归档中的失败仍是失败。完整 A26 历史源码重放 `--history` 需另用含相应提交的 Git 仓库。

R1 结果见[历史验收导航](acceptance/README.md)。`docs/REVIEW.html` 是旧版仪表板。准备好工具链后，执行 `python scripts/check-review.py` 可[构建和仿真三个模板](REVIEW.md)。

保留整套目录。`dist` 中有预编译的 `ss.exe`、独立复核器 `ss-verify.exe`、`SSStudio.exe`、WebView2 加载器和托管接口、`web` 和本地 VSIX。上级目录中的 Rust、C、汇编、配置器、证明和模板都是 SDK 的一部分。移动时请一起移动。

1. 已准备好工具链时，可直接运行 `dist\SSStudio.exe`。也可使用 PowerShell 7，切到解压后的 SDK 根目录，执行下面的命令。用自己的空目录替换示例路径。
2. 若从其他 SDK 的终端启动，先重新加载当前目录的环境脚本。`SSRTOS_SDK` 指向旧位置时可能选中旧模板或旧编译器接口。

```powershell
. .\scripts\env.ps1
ss doctor
ss help
ss new D:\Projects\Demo minimal --mcu STM32F407VET6
ss build D:\Projects\Demo
ss verify D:\Projects\Demo
ss-verify D:\Projects\Demo build
ss test D:\Projects\Demo
ss verify D:\Projects\Demo --simulation
```

`ss build` 生成普通固件。`ss test` 在单独目录运行仿真，以上操作均不会连接或烧写板卡。`ss-verify` 只检查链接结果，`ss verify` 另外复查源码、构建输入和必要的证明。

在 VS Code 使用“从 VSIX 安装”选择 `dist\ssrtos-0.1.0.vsix`。打开含 `hardware.toml` 和 `system.toml` 的工程目录。有关 SDK 路径和扩展选项见 [VS Code 说明](../tools/vscode/README.md)。

## 依赖和使用范围

- 配置界面需要 Windows x64、.NET Framework 4.8 和 WebView2 Runtime。编译固件仍需 Rust 1.90、相应裸机标准库、Arm GNU Toolchain 14.3.Rel1 等。仿真需要 QEMU 和 Arm GDB，证明需要 Lean 4.19.0，可选库可能首次下载 Cargo.lock 中的依赖。详见[主说明](../README.md)。
- `scripts/env.ps1` 默认工具根目录为 `D:\Tools\Environment`。可在加载脚本前设置 `SS_TOOLS`。脚本和 SSStudio 都会查找工具根目录内现有的 `Rust\cargo\bin`、`Lean\4.19.0\bin`、`ArmGNU\14.3-rel1\bin`、`OpenOCD\20250710-0.12.0\bin` 和 `ZephyrSDK\zephyr-sdk-1.0.1\hosttools\qemu`。其他安装位置可通过已有 PATH 使用。重复加载同一 SDK 不会反复追加搜索目录，脚本只影响当前会话。
- 开发工具、探针、板卡和外部库均有各自的使用条件。见[上游清单](DEPENDENCIES.md)和工具包内的 `notices`。工程包不代替工具链安装，运行已打包界面不需要前端开发用的 Node 模块。
- 先核对硬件接线和负载。分别查看模式、构建复核结果和板级测试条件。历史实板样本不保证当前工程的硬实时指标。

## 三款 STM32 的示例工程包

两个压缩包均按 STM32F407VET6、STM32G474RCT6 和 STM32H743ZIT6 分目录。先解压，选择对应芯片目录，使用 SSStudio 打开含 `hardware.toml` 和 `system.toml` 的工程。可以直接查看 `prebuilt/report.md`。改动源码后，按 [应用开发](APPLICATION_DEVELOPMENT.md) 重新构建和复核自己工程的 `.ss` 制品。

| 工程包 | 每款芯片的工程 | 如何判断结果 |
| --- | --- | --- |
| `SSRTOS-0.1.0-boards.zip` | `minimal`、`control_loop`、`services` | 最小内存心跳到第 3 个节拍。闭环和服务工程的仿真预期零故障。闭环保留 SSJ1，便于对照[实测](CONTROL_LOOP.md) |
| `SSRTOS-0.1.0-protected-boards.zip` | `pipeline`、`records` | 入门优先打开 `pipeline`，仿真验证 16 帧并以零故障结束。`records` 在第 5 帧主动触发一次异常，继续检查消息和其他应用的进展 |

`pipeline` 中三个应用各占 20 个节拍窗口，采用 500 Hz 的节拍。C 端按 307 递增，取 12 位模拟样本，Rust 用之前均值与新样本的整数平均值更新 State，第二个 C 端独立核对序号、代次和前 16 个预期值。第 14 帧输入从 3991 回绕到 202，均值应为 1943。真实目标固件不主动结束。可观察私有对象 `s_pipeline`。`failure` 为 1、2、3、4 分别表示读取失败、范围或代次异常、向量或序号不符、周期提交失败。需要同时看样本是否在推进，单看故障字段为零无法断定健康。

### 无探针检查

把两个 ZIP 和同名的 `.zip.sha256` 放在一起。从同版 SDK 根目录运行下面的命令，将示例路径改为自己的目录。省略 `--unpack` 只检查，提供时需使用已存在的父目录。解压目标子目录已存在会报错，避免覆盖工作副本。

```powershell
python scripts/check-boards.py D:\Kits\SSRTOS-0.1.0-boards.zip D:\Kits\SSRTOS-0.1.0-protected-boards.zip --unpack D:\Projects
```

离线脚本核对侧边摘要、每个文件、同版 SDK 可生成的源码、模式和型号、ELF / HEX / BIN 的装载关系及资源摘要。`control_loop`、`services` 和 `records` 还要与[硬件输入基线](../tests/acceptance/validation/firmware.json)的源文件、配置和 ELF 摘要一致。`pipeline` 对应[独立板测](acceptance/PIPELINE.md)与[输入和观测](../tests/acceptance/validation/pipeline.json)。`minimal` 的[心跳和恢复试验](acceptance/MINIMAL.md)逐板核对冻结的[输入](../tests/acceptance/validation/minimal_inputs.json)及[记录](../tests/acceptance/validation/minimal.json)。三个型号各五个工程均可关联实板观测。历史观测仍受[各板条件](acceptance/README.md)限制。摘要用于发现内容变化，请另行确认文件来源。此命令不执行压缩包中的代码，不重跑证明或仿真。

### 从 SDK 重建

准备好上文所列的交叉工具、QEMU、GDB 和 Lean。在完整解压的 SDK 根目录执行下列命令，从 Git 源码运行则先构建调试版 CLI 和独立复核器。脚本分别生成两个 ZIP 和摘要，覆盖 `dist` 下的同名包。全部工程分别执行目标构建、代理仿真和两类制品的独立复核。最后一条为可选的包一致性反例检查。

```powershell
. .\scripts\env.ps1
python scripts/build-boards.py
python scripts/build-protected.py
python scripts/check-boards.py
python tests/host/board_archives.py
```

同时有 SDK 和两个工程包时，可以在 SDK 根目录用 `python tests/host/installed_examples.py --dir D:\Kits` 做更完整的离线试用。该目录需放置三个同版 ZIP 和摘要文件。脚本在临时目录解压，使用解出的 CLI 和独立复核器，默认重建 H743 的 `pipeline`、G474 的 `services`、F407 的 `records`。使用 `--all` 重建并仿真全部 15 个示例。这需要本机交叉编译与 Lean、QEMU 等工具。H743 测试会临时改变示例副本的一处采样步长，检查直接改动、传播影响和旧镜像拒绝。不会修改工作副本或使用探针。

`prebuilt` 只提供目标 ELF、HEX、BIN、镜像清单及资源报告。重新构建写入 `.ss`，保留原参考文件。两个系列均使用内部时钟和 128 KiB Flash 布局，未配置应用输出引脚。构建和核对过程中不访问探针。仅在确认板型、接线、隔离条件和固件覆盖范围后上板，启动新固件会改变原程序与外设状态。

### 从三份归档复现便携包

在已经核对的同版 SDK 或 Git 源码根目录运行。`D:\Kits` 放置三个原始 ZIP 和三个摘要文件。脚本只使用本地验证代码，生成到输入目录或通过 `--output` 指定的已有目录。已有同名输出时，直接使用 `--check` 从头构建并逐字节比较，不覆盖原件。

```powershell
python scripts/build-portable.py --dir D:\Kits
python scripts/build-portable.py --dir D:\Kits --check
python tests/host/portable.py --dir D:\Kits
```

从 Git 运行时，少数归档 JSON 可能在工作区使用 CRLF。只有换行差异、该文件在 Git 中干净且提交中的原始字节与 SDK 一致时才可复用。解压后的 SDK 要求严格字节匹配。此规则只用于比对归档 JSON，不适用于编译输入和原始命令摘要。

最后一条命令在临时目录复查解压、三个独立压缩包的字节一致性、重复清单和内容变化等。另可配置 Edge 和 playwright-core 后执行 `node tests/host/portable.cjs D:\Kits\SSRTOS-0.1.0-R1-windows-x64`，需要提前解压。这个测试检查 15 种选择、命令、界面宽度和本地链接，不连接硬件。生成便携包不会重新执行主机编译、证明或板测。

## 本地生成候选包

在干净的 Git 修订中准备[第三方依赖](DEPENDENCIES.md)、工具、[审查所需的解析器](ALPHA_REVIEW.md)、VS Code 与本机浏览器。使用全新的输出目录。下列命令构建 Windows 套件、复查独立安装、生成四份本地候选 ZIP 和校验、建立静态预览。不会推送或部署。

```powershell
. .\scripts\env.ps1
.\scripts\build-alpha.ps1 -OutputDirectory dist/v0.1.0-alpha.1
python scripts/alpha_release.py --verify dist/v0.1.0-alpha.1 --review
```

浏览器打开 `site/index.html` 可离线查看页面。`site` 和上级 ZIP 需要一起移动，才能保持本地下载链接有效。`--review` 从已核对的源码重算审查表。单独执行 `python scripts/check-source-sdk.py --assets dist/v0.1.0-alpha.1` 会在无 Git、无预编译工具的临时中文目录，从 SDK 源码编译 CLI 和独立复核器。对照单独示例包，分别构建并仿真 F407VE 的 `components` 和 `dual_storage`。前者显式选择 VE，默认模板为 VG，两者不共用工程摘要。后者还逐项比对目标、仿真 ELF 和 BIN 与配置证明数量。

Windows 包始终记录每个文件的原始 SHA-256。Framework 编译的 `SSStudio.exe` 与前一份已测试工具的对比只允许本次布局的 PE 编译时间和单一 .NET 模块标识发生变化。仅在内存临时副本中代入原值后对比整个文件摘要，其余任一字节不同都须复审。CLI、验证器、WebView2、页面 HTML 和样式须与预检包逐字节一致。`web/studio.js` 更新了存储时限提示，按[最新桌面回归记录](../tests/alpha/results/studio-storage.json)逐字节核对，连同前端源文件、构建脚本和检查程序一起锁定。VSIX 的 17 个成员中仅 `extension/out/web/studio.js` 同步更新，完整 VSIX 和内嵌脚本分别核对。默认验证避免依赖外部解析器。校验未签署的空表不代表独立审核完成。单独构建旧版格式的 Windows 组件见下文。

## 从本地 Git 源码构建

在已提交源码的干净工作区准备 Rust 文档组件、Cargo 包缓存和界面工具。使用以下命令测试桌面和 VS Code 宿主。

```powershell
. .\scripts\env.ps1
cargo fetch --locked
.\scripts\setup-ui.ps1
.\scripts\build-release.ps1 -Test -VSCode
```

仅检查打包输入可运行 `python scripts/release.py --check-sources`。由 Git 树逐项核对公开源码、模板、社区驱动、移植检查、Lean 文件、台架夹具和重放数据。打包脚本检查目录和扩展名、Git 文件类型、个人目录特征、重复文件名与额外工具。新增文件类型须先复核 `scripts/kit_layout.py`。探针原始日志和私有记录应始终留在仓库外，自动检查无法识别所有敏感内容。

`build-release.ps1` 从预备好的依赖离线构建主机工具，核对 VSIX、SSStudio 界面、API 与配置模式，打包到 `dist\SSRTOS-0.1.0-windows-x64.zip`，并从含中文和空格的新目录重放。默认只重放记录并核对解压内容。附加 `-Test` 启动工具与桌面自检，`-VSCode` 再在独立配置目录安装并测试扩展。也可以单独复查本机包。

```powershell
python scripts/release.py --check
python scripts/check-release.py --records-only
python scripts/check-release.py --desktop --vscode
```

桌面检查还会在独立 PowerShell 进程测试工具路径。覆盖缺失目录、含空格和方括号的工具根、重复加载和本地 CLI 选择。解压后的完整检查覆盖模板目录、社区驱动授权预览和 `stepped_io` 的仿真拒绝。Standard 检查普通固件与仿真。Protected 使用 `protected_memory` 构建并分别复核两种镜像，核对仿真的 4 次预期异常、独立验镜摘要、Lean 和影响分析。`realtime` 重放只给出条件模型结论，硬件时间上界保留 UNKNOWN。

包内的 `notices`、WebView2 声明、扩展许可和 `docs/licenses` 各自对应原组件。自研部分采用 [MIT](../LICENSE)。来源未确认的两组 `NOASSERTION` 示例未随包提供。请查阅[分发核查表](LICENSE_REVIEW.md)。

Windows 上 GDB 偶尔用系统代码页输出重新加载符号时的路径。CLI 保留原始 `debugger.log`，只按 ASCII 解析自有的断点记录，并核对入口地址、故障计数和终止记录。带时间约束的 ARM 自检还要求 QEMU 支持 `-d exec,nochain -dfilter`，`simulation.log` 标明入口记录来源。只对自己构建或可确认来源的工程包运行这些程序。
