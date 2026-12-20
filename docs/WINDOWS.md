# Windows x64 工程包

## 从解压目录开始

建议先用浏览器打开 `docs/REVIEW.html`。在根目录运行 `python scripts/check-review.py --records-only` 即可核对归档。准备好工具链后，去掉 `--records-only` 可[构建和仿真三个模板](REVIEW.md)，无需连接硬件。

保留整套目录。`dist` 中有预编译的 `ss.exe`、独立复核器 `ss-verify.exe`、`SSStudio.exe`、WebView2 运行库、`web` 和本地 VSIX。上级目录中的 Rust、C、汇编、配置器、证明和模板都是 SDK 的一部分。移动时请一起移动。

1. 比对同一来源提供的 ZIP 的 SHA-256，再解压到 D 盘短路径。`manifest.json` 包含构建源码版本和逐文件摘要。摘要用于检测内容差异，无法单独认证发布者。
2. 已准备好工具链时，可直接运行 `dist\SSStudio.exe`。也可使用 PowerShell 7，切到解压后的 SDK 根目录，执行下面的命令。用自己的空目录替换示例路径。
3. 若从其他 SDK 的终端启动，先重新加载当前目录的环境脚本。`SSRTOS_SDK` 指向旧位置时可能选中旧模板或旧编译器接口。

```powershell
. .\scripts\env.ps1
ss doctor
ss help
ss new D:\Projects\Demo minimal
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
- 这是 V0.1 工程开发版。请先核对硬件接线和负载。不得把历史实板样本作为当前工程的硬实时保证。正式 Protected 构建仍被拒绝。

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

脚本构建 CLI、桌面和插件，比较两份界面的静态资源，再把 Git 快照、预编译工具和上游声明打进 `dist\SSRTOS-0.1.0-windows-x64.zip`。不收入工作区内的 `target`、私有探针日志、工程缓存、编译器或其他用户文件。`-Test` 从新目录检查普通与仿真镜像、独立复核、正式 Protected 拒绝、Lean 契约和桌面自检。`-VSCode` 还会在隔离的 VS Code 配置目录中安装并测试扩展。

```powershell
python scripts/release.py --check
python scripts/check-release.py --desktop --vscode
```

第一条复核压缩包和逐文件摘要，第二条在含中文及空格的临时目录执行工具。Minimal 要求成功启动、进入线程并观察三个节拍。Telemetry 要求固件自检返回零且故障数为零。

Windows 上 GDB 偶尔用系统代码页输出重新加载符号时的路径。CLI 保留原始 `debugger.log`，只按 ASCII 解析自有的断点记录，并核对入口地址、故障计数和终止记录。带时间约束的 ARM 自检还要求 QEMU 支持 `-d exec,nochain -dfilter`，`simulation.log` 标明入口记录来源。只对自己构建或可确认来源的工程包运行这些程序。
