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
