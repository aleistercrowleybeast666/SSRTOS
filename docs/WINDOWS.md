# Windows x64 工程包

## 从解压目录开始

确认 ZIP 来源并核对独立保存的 SHA-256 后，解压到 D 盘短路径。要离线检查包内文件和历史记录，在解压根目录用 Python 3.11 或更高版本运行以下命令。无需连接开发板、安装编译器或保留 Git 历史。

```powershell
python scripts/release.py --check-installed
python scripts/check-review.py --records-only --assurance
```

第一条按 `manifest.json` 复核版本、文件摘要和打包清单，只覆盖清单中列出的文件。它不能独立验证来源。第二条核对[示例历史](EXAMPLE_RESULTS.md)、[台架检查点](../tests/acceptance/README.md)和 A26 历史结果。重放 PASS 表示保存的记录符合原判据和索引，归档中的失败仍是失败。完整 A26 历史源码重放 `--history` 需另用含相应提交的 Git 仓库。

当前结果见[验收导航](acceptance/README.md)。`docs/REVIEW.html` 是旧版仪表板。准备好工具链后，执行 `python scripts/check-review.py` 可[构建和仿真三个模板](REVIEW.md)。

保留整套目录。`dist` 中有预编译的 `ss.exe`、独立复核器 `ss-verify.exe`、`SSStudio.exe`、WebView2 运行库、`web` 和本地 VSIX。上级目录中的 Rust、C、汇编、配置器、证明和模板都是 SDK 的一部分。移动时请一起移动。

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
- `scripts/env.ps1` 默认工具根目录为 `D:\Tools\Environment`。可在加载脚本前设置 `SS_TOOLS`。原有工具也可从 PATH 发现。脚本只影响当前会话。
- 开发工具、探针、板卡和外部库均有各自的使用条件。见[上游清单](DEPENDENCIES.md)和工具包内的 `notices`。工程包不代替工具链安装，运行已打包界面不需要前端开发用的 Node 模块。
- 先核对硬件接线和负载。分别查看模式、构建复核结果和板级测试条件。历史实板样本不保证当前工程的硬实时指标。

## 导出三款 STM32 的工程与目标镜像

使用 SDK 根目录下的 `python scripts/build-boards.py`。对 STM32F407VET6、STM32G474RCT6、STM32H743ZIT6 分别创建 `minimal`、`control_loop` 与 `services`。九个工程都在临时目录独立构建、仿真和复核，再输出 `dist/SSRTOS-0.1.0-boards.zip` 及其 SHA-256 文件。脚本没有烧录或探针步骤。

解压后在 SSStudio 打开对应的芯片与工程子目录。模板均使用内部时钟和 128 KiB Flash 布局，未配置输出引脚。闭环工程保留 SSJ1，便于对照[实板测量](CONTROL_LOOP.md)。`prebuilt` 中为目标 ELF、HEX、BIN 和只读参考报告。工程的正常构建和验证使用 `.ss` 目录，不会改写参考文件。

固件属于开发测试用途。只有在板型、接线、隔离条件和固件覆盖范围都确认后才适合上板。无外设输出的示例也会改变整机原来运行的程序。包内全套工程的仿真结果不可外推为九份固件均已上板。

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

解压后的完整检查覆盖模板目录、社区驱动授权预览和 `stepped_io` 的仿真拒绝。Standard 检查普通固件与仿真。Protected 使用 `protected_memory` 构建并分别复核两种镜像，核对仿真的 4 次预期异常、独立验镜摘要、Lean 和影响分析。`realtime` 重放只给出条件模型结论，硬件时间上界保留 UNKNOWN。

包内的 `notices`、WebView2 声明、扩展许可和 `docs/licenses` 各自对应原组件。社区示例的 `NOASSERTION` 不代表获得授权。随包提供第三方声明不会为 SSRTOS 自有代码选择许可证。

Windows 上 GDB 偶尔用系统代码页输出重新加载符号时的路径。CLI 保留原始 `debugger.log`，只按 ASCII 解析自有的断点记录，并核对入口地址、故障计数和终止记录。带时间约束的 ARM 自检还要求 QEMU 支持 `-d exec,nochain -dfilter`，`simulation.log` 标明入口记录来源。只对自己构建或可确认来源的工程包运行这些程序。
