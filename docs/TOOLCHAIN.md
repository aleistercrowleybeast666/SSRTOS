# Windows 工具链

新建工程自带 SDK 和离线 Cargo 依赖。主机上的编译器、证明器、仿真器、Python 与调试工具独立安装，可在多个工程间共享。

从工程目录运行下列命令。也可在安装目录的 `dist` 下使用相同的 `ss.exe`。先看实际要用的组件，缺什么再装什么。

```powershell
.\ss.cmd toolchain list --mcu STM32F407VET6
$plan = (.\ss.cmd toolchain install arm --json | ConvertFrom-Json).data
$plan
# 核对来源、许可证、目录、摘要后再执行
.\ss.cmd toolchain install arm --apply --review $plan.review
.\ss.cmd toolchain list --mcu STM32F407VET6
```

* 用环境变量 `SS_TOOLS` 指向本机的绝对工具根目录。托管安装位于其 `SSRTOS-Tools` 子目录。没有显式设置时，优先使用自定义的 `SSRTOS_HOME\Tools`、已存在的 `D:\Tools\Environment`，再使用本地应用数据中的 `SSRTOS\Tools`。目录须可写。命令行、桌面程序和扩展不修改系统 PATH。
* 已选目录的托管版优先，其次检查显式工具根的兼容布局、PATH 和常见安装目录。`SSRTOS_PATH_ONLY=1` 关闭额外查找。检查页的路径、版本、缺失程序和目标库用于诊断。Protected 制品仍需单独检查编译参数、标准库、证明和最终二进制。
* 安装前可以自行从对应上游取得文件。预览和执行两次都加 `--archive "本地文件路径"`。文件必须匹配 [固定清单](../tools/cli/src/toolchain.rs) 中的 SHA-256。Rust 安装器本身也可本地提供，但仍需要联网获取 Rust 与目标库。已配好工具链的工程离线构建不执行安装器。
* 仅在 Windows x64 下测试。需要系统 curl 和较新的 bsdtar，分别支持 HTTPS 和对应归档格式。安装先写新临时目录，核对摘要、条目和程序再更名，不接管已存在的安装。系统中断后应检查安装目录与磁盘空间。工具均沿用上游授权，SDK 不附带这些工具的安装包。

| 组件 | 用途与版本 | 身份依据 |
| --- | --- | --- |
| `rust` | Rust 1.90.0 GNU、Cargo、五个 Cortex-M 目标 | [rustup 1.28.2 Windows GNU](https://rust-lang.github.io/rustup/installation/other.html) 的[固定安装器摘要](https://static.rust-lang.org/rustup/archive/1.28.2/x86_64-pc-windows-gnu/rustup-init.exe.sha256)。其余组件由 rustup 下载并核对 |
| `arm` | Arm GNU Toolchain 14.3.Rel1、binutils、GDB | [Arm 官方 i686 归档摘要](https://developer.arm.com/-/media/Files/downloads/gnu/14.3.rel1/binrel/arm-gnu-toolchain-14.3.rel1-mingw-w64-i686-arm-none-eabi.zip.sha256asc) |
| `lean` | Protected 证明使用 Lean 4.19.0 | [上游 Windows tar.zst](https://github.com/leanprover/lean4/releases/tag/v4.19.0) 和[本地已核对的归档](ALPHA_REVIEW.md)，没有独立上游 SHA-256 记录 |
| `python` | 导入本地 STM32 数据库，嵌入版 3.13.12 | [PSF 的 Windows x64 归档摘要](https://www.python.org/downloads/release/python-31312/) |
| `qemu` | CPU 仿真使用 Zephyr SDK 1.0.1 的 Windows hosttools；需要 Rust GNU 的 GCC 运行库，调试还用到 Arm GDB | [Zephyr 发布资产](https://github.com/zephyrproject-rtos/sdk-ng/releases/tag/v1.0.1) 摘要 |
| `openocd` | 烧录和调试，xPack 0.12.0-7 | [xPack 发布资产](https://github.com/xpack-dev-tools/openocd-xpack/releases/tag/v0.12.0-7) 摘要。工具能启动不代表探针或板卡已验证 |

在只保留系统 PATH 的主机上，Zephyr 随附的 pixman 和 JPEG 组件会额外查找 `libgcc_s_seh-1.dll`。CLI 从 Rust GNU 1.90.0 的 `RUSTUP_HOME` 定位这份运行库。选择其他宿主环境时，请在 PATH 提供匹配的 MinGW 运行库。仅安装 QEMU 的可执行文件不足以进行仿真。

若需要修改已注册的工具版本，可以切换 `SS_TOOLS` 或使用经过核实的 PATH。已生成的快照、制品和验证证据随工具变化重新判定。保留[历史归档身份记录](../tests/alpha/results/origins.json) 作为指定实验环境的独立依据。
