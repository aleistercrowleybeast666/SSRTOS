# SSRTOS V0.1

Static & Stable Real-Time Operating System · 静态稳定实时操作系统

面向 MCU 的自研静态优先实时系统与工具链。开发状态见 [进度](docs/STATUS.md) 和 [路线](docs/ROADMAP.md)。没有得到正式 Protected 验证或第三方安全认证。

## 在 Windows 上开始

在仓库根目录打开 PowerShell 7。使用 Rust 1.90、ARM GNU 14.3.Rel1、Python 3.11+、主机 GCC。已有独立工具链时可以直接在 PATH 中提供。环境脚本仅设置当前进程，支持以 SS_TOOLS 指向本机工具目录。

```powershell
. .\scripts\env.ps1
cargo test --workspace --locked
python scripts/check.py
```

查看 [系统层次](docs/ARCHITECTURE.md)、[公共 ABI](docs/API.md)、[配置](docs/CONFIGURATION.md)、[移植](docs/PORTING.md)。

## 第一个工程

```powershell
. .\scripts\env.ps1
cargo build -p ss-cli -p ss-verify --locked
ss doctor
ss new D:\Work\my_control components
ss validate D:\Work\my_control
ss build D:\Work\my_control
ss verify D:\Work\my_control
ss report D:\Work\my_control --json
```

将示例路径换成一个空目录。用户维护 hardware.toml 和 system.toml，编译输出、链接脚本和证据在工程的 .ss/build 中。板级信息是参考配置，实际硬件连接前需核对型号、时钟、存储和调试接口。查看 [应用开发](docs/APPLICATION_DEVELOPMENT.md)、[驱动开发](docs/DRIVER_DEVELOPMENT.md)、[Protected 开发版](docs/PROTECTED.md)、[验证与证据](docs/VERIFICATION.md)、[安全手册](docs/SAFETY_MANUAL.md) 和 [已知问题](docs/KNOWN_ISSUES.md)。
