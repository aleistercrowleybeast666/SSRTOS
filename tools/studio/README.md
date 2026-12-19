# SSStudio

独立的 Windows x64 配置工具。SSStudio.exe 通过本机 WebView2 加载打包在 web 目录的 TypeScript 界面，应用的内置 CLI 白名单限于 SDK 工程操作。它不会把任意字符串交给命令解释器。仅打开自己信任的工程。启动时可以传工程目录、system.toml 或 hardware.toml。

```powershell
. .\scripts\env.ps1
cargo build --locked -p ss-cli -p ss-verify
.\scripts\setup-ui.ps1
.\scripts\build-studio.ps1
.\scripts\check-studio.ps1
.\tools\studio\out\SSStudio.exe .\examples\components --page connections
```

需要 Windows x64、.NET Framework 4.8、WebView2 Runtime、PowerShell 7 和 Node.js。构建依赖锁定在 tools/frontend，安装到 `D:\Tools\Environment\SSRTOS-UI`。可用 SS_TOOLS 指定工具总目录，SS_UI_TOOLS 指定 UI 依赖目录，SSRTOS_SDK 指定 SDK 根，SSRTOS_STUDIO_DATA 指定可写的本地浏览器资料目录。独立运行时保留 web、WebView2*.txt、相关 DLL、CLI 和 SDK 源文件。分发物在 dist。

## 工作流

1. 新建工程，选择模板和空的目标位置。硬件页选择精确芯片，填入板名与复位参数。引脚页可预览 IOC，采用后仍是草稿。
2. 在应用与线程页添加静态入口和端口。新应用先保存，再用“生成入口”补齐尚不存在的单文件应用。复杂多文件和私有设备初始化由开发者实现。
3. 在连接图拖动模块标题。由输出拖至输入，或依次选择两个端口。选择输出后创建主题，在连接属性中将源切换为 @主题。布局可重新排版并缩放。表单与 TOML 共用 ss draft，语法损坏的文件可在配置源码页修复。
4. 校验并保存。磁盘修订改变时保存会被拒绝，备份在 .ss/backups。Protected 的默认建议值需逐一复查，特别是分区容量和预算。切换到 Protected 时会打开强制选项，程序只请求显式的开发版构建。
5. 检测工具链，构建或运行仿真，随后查看资源分析和安全验证。实板操作默认为预演。实际烧录、调试及串口会话需确认型号、板卡及每次操作。调试启动本地 OpenOCD 并暂停目标，结束时需停止该会话。Shell 只有在配置了控制台的工程中可用。

测试用 --self-test 在独立缓存目录新建工程，保存、构建、检查图形化报告并复核映像。不会操作硬件。脚本另在隔离的无头 Edge 上用真实 CLI 操作桌面及窄面板布局。测试资料和截图均位于 D 盘缓存。

## 检查实时性

1. 从 `realtime` 模板创建工程。在“内核”页检查每帧中断与内核开销，再展开停止延迟参数。模板中的数字只用于演示。新建假设采用零占位，须自行填入有依据的上界。
2. 在“安全验证”页选择“验证工程”。可单独检查线程时限、最小供给见证、停止延迟及按预算汇总的执行时间。没有提供的上界保持未知。
3. 选择“复核工程”重放 Lean 证明。选择“验证多架构”或“复核多架构”检查独立的参考情形。修改配置后需要保存草稿并重新验证。CLI 的严格模式见[实时性文档](../../docs/REALTIME.md)。
4. 使用 `m0`、`m0plus`、`m33` 等 CPU 参考模板时，硬件页会说明实际 QEMU 模型。调试页只提供仿真，不开放探针和串口操作。

## 有线探针

在“调试与串口”里，F407、G474、H743 可选 `cmsis-dap`（DAPLink v2 USB Bulk）或 `stlink`。先核对板卡、芯片容量和供电，再填探针序列号。更换调试器、工程或目标后需重新输入。DAPLink 的“识别预演”只列出计划。“读取芯片信息”在确认后读取 CPU、型号与容量。实际烧录和调试另行确认，烧录会覆盖程序并复位，调试会停核。

[台架用例](../../tests/hardware/README.md)可读取预先约定的测试状态。DMA 只允许在线读取。采集开启 `cycle_trace` 或 `schedule_trace` 的普通固件会短暂停核并恢复，逐节拍记录要求 CMSIS-DAP。预演不访问硬件，采集计划也需通过本地镜像复核。所有实机命令最终由同一套 CLI 与台架脚本执行。
