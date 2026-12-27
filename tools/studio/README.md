# <img src="../../website/mark.svg" alt="" width="32" height="32" align="absmiddle"> SSStudio

Windows x64 工程开发工具。SSStudio.exe 通过本机 WebView2 加载打包在 web 目录的 TypeScript 界面，应用的内置 CLI 白名单限于 SDK 工程操作。它不会把任意字符串交给命令解释器。仅打开自己信任的工程。启动时可以传工程目录、`.ssrtos` 工程入口、`system.toml` 或 `hardware.toml`。

[便携版](../../docs/WINDOWS.md#ssstudio-便携版)完整解压后双击首层 `SSStudio.exe`，支持拖入工程。按需运行一次 `Associate.cmd`，即可在当前账户双击工程文件。旧工程在 TOML 页点「生成 .ssrtos」或执行新版 `ss entry <目录>`。入口只含 `SSRTOS project v1` 一行，允许 LF、CRLF 或无末尾换行。不要在里面写路径。可将它随项目提交 Git。

在便携版或 SDK 的 `dist` 目录用 `.\SSStudio.exe --check-project <路径>` 可不启动窗口检查工程解析。成功时返回默认页、工程、SDK 和配置摘要。交互启动仍允许打开有错误的 TOML 以便修复。

打开已有工程后先看“工程 → 工程结构”。点应用查看线程、端口、连接和源码，点线看通道、容量与策略，点主题看发布者和订阅者。看图和编辑共用同一张画布。需要改路由时点“编辑连接”，结束后点“返回查看”。切换状态保留当前视野，写回 TOML 仍需点“保存”。按 Ctrl+R 可重新载入。直接修改工程根目录的 `system.toml` 或 `hardware.toml` 后，无草稿的结构页和授权页会自动读取。其他页面、未保存草稿和磁盘冲突都先提示，保留本地内容。

“工程 → 驱动与授权”把每个包声明的接口需求和宿主实际配置并排显示。相同编号对应同一条授权。能覆盖某一个接口的授权可能对其他用途也有必要。先检查其他接口，再决定是否缩减。注册包与宿主共用权限和地址空间。要单独限制驱动，请选用启用保护的独立应用，明确配置设备授权并通过端口连接业务应用。见[驱动包说明](../../docs/DRIVER_PACKAGES.md)。

从完整 SDK 根目录用 `python scripts/prepare-structure.py D:\Projects\MapExamples --verify` 可生成三个[可编辑示例](../../docs/PROJECT_START.md)，结构页和授权页分别可用 `--page structure` 和 `--page drivers` 直接打开。`--verify` 启用目标构建、QEMU 和制品复核，默认只生成独立工程并检查配置。

选择 STM32 时，在“已安装平台”中按“运行能力”和“验证记录”筛选，选择或输入精确料号，点击“评估型号”。界面会显示可用模板、资源限制、启动前提及历史实板依据。选“新建 Protected 工程”会使用建议的普通或小容量模板。若没有该入口，先查看限制原因。也可从 IOC 导入后检查冲突。仅在审核并构建实际工程后检查镜像，实板另行验证。命令行等价流程见[三档能力与验证记录说明](../../docs/PROTECTED_PORTS.md)。

```powershell
. .\scripts\env.ps1
cargo build --locked -p ss-cli -p ss-verify
.\scripts\setup-ui.ps1
.\scripts\build-studio.ps1
.\scripts\check-studio.ps1
.\tools\studio\out\SSStudio.exe .\examples\components --page connections
```

需要 Windows x64、.NET Framework 4.8、WebView2 Runtime、PowerShell 7 和 Node.js。构建依赖锁定在 tools/frontend，安装到 `D:\Tools\Environment\SSRTOS-UI`。可用 SS_TOOLS 指定工具总目录，SS_UI_TOOLS 指定 UI 依赖目录，SSRTOS_SDK 指定 SDK 根，SSRTOS_STUDIO_DATA 指定可写的本地浏览器资料目录。独立运行时保留 web、WebView2*.txt、相关 DLL、CLI 和 SDK 源文件。分发物在 dist。

## 语言与外观

[中文浅色截图](../../docs/images/studio-zh-light.png) · [English dark screenshot](../../docs/images/studio-en-dark.png)

右上角 `EN` 或“中文”切换界面语言。月亮图标启用蓝色深色主题，太阳图标恢复蓝色浅色主题。首次启动使用中文浅色，桌面版和 VS Code 各自保存偏好，不改动工程。系统文件选择器的系统按钮由 Windows 决定。用户文件、配置键、编译错误、串口输出和工具日志保留原文。

- 宽窗口用左上角菜单折叠导航栏。窄窗口同一按钮临时展开文字导航，按 Esc 关闭。
- 新建工程时可先填名称，再按用途、模板 ID 或芯片查找。筛选不会自动更换已选模板。创建前核对按钮旁显示的模板 ID。
- 内核页默认折叠未启用的“采样与调度记录”。选定记录类型后再次进入此页会展开相应配置。
- Protected 实板可选“TIM5 预算观测”（`kernel.budget_trace`，默认关闭）。F407、G474、H743 须使用主 SRAM 并关闭 DCache。额外预留 16,480 B 内核 RAM，使用 SWD 读取连续 512 个计费区间及 SVC、PendSV 等屏蔽段。`ss cycles` 不采集此记录，`ss test` 会返回 SS512。观测可能改变执行时间，不能将实测最大值作为 WCET。
- 在“验证结果 → 实时性验证”中，可以分别查看当前工程的 WCET 声明和三块板上归档基准固件的实测最大值。数值由[周期记录](../../docs/PERFORMANCE_HARDWARE.md)生成。测量与当前应用互相独立，不能直接替代 WCET。停止延迟上界仅在列出的假设成立时有效。

## Language and appearance

Select **EN** or **中文** in the top right to change the interface language. The moon and sun switch between dark and light blue themes. The desktop app and VS Code remember their own view settings. Neither edits project files. Source text, device names and raw tool output keep their original spelling.

Use the menu button to collapse the sidebar or show the labels in a narrow window. Search templates by name, ID or MCU, check the selected ID and choose a parent folder. To review timing, open **Verification → Timing verification**. The declared task times come from the project. The measured maxima come from separate benchmark images. A conditional stop bound is valid only under its stated assumptions.

## 画布操作

| 操作 | 鼠标和键盘 |
| --- | --- |
| 缩放 | 对着目标滚动滚轮。也可点 − 和 +，或让画布获得焦点后按 `-` 和 `+` |
| 平移 | 在空白处按住左键拖动。在任意节点或连线上也可右键或中键拖动。画布获得焦点时还可用方向键 |
| 移动应用 | 左键拖标题，按 Esc 可取消本次拖动。底部 Bus 和引线会跟随应用布局 |
| 显示全图 | 点缩放百分比，或在画布内按 `0`。保留手动排布 |
| 恢复自动排布 | 点“自动布局”。布局仅保留在本次浏览期间 |
| 扩大画布 | 点“收起详情”。再次点击或在查看状态中选择节点或连线恢复详情 |

Scroll to zoom around the pointer. Drag empty space or right-drag anywhere to pan. Drag a title to move a node. Click the percentage or press `0` to fit. **Edit links** and **Back to view** use the same map. Save explicitly to write changes to TOML.

### 消息总线

`system.toml` 的每个 `[[topics]]` 对应画布下方一条 Bus。箭头向下表示发布，向上表示订阅。应用之间直接相连的端口仍按点对点绘制。点击横条核对发布端和全部订阅者，点击引线查看单条订阅的通道、容量和溢出策略。多条 Bus 分行排列，横条不占应用列。

在“编辑连接”中点输出端，再点“新增 Bus”。在右栏修改主题名或发布端。从横条右侧的“订阅”拉到目标输入端，也可以依次点击。删除已有订阅的 Bus 时，确认框会列出将一同移除的订阅。直连和其他总线保留。图上的 Bus 表示消息关系，不授予 CAN、I²C 等物理设备权限。

Each `[[topics]]` entry is a horizontal bus below the app cards. Arrows point from the publisher down to the bus and from the bus up to its subscribers. Select **Edit links**, choose an output, then **Add bus**. Drag **Subscribe** to an input. Direct links stay separate.

## 六个工作区

| 主入口 | 用途 |
| --- | --- |
| 工程 Project | 工程结构、连接编辑、驱动与授权 |
| 硬件 Hardware | 芯片、平台预设、静态时钟树、板级差异、引脚、IOC 与逻辑设备 |
| 应用 Applications | 应用与线程、权限、调度、系统服务及内核设置 |
| 代码 Code | 工程文件和 TOML 两个标签。打开、创建、编辑、改名和定位编译错误 |
| 构建 Build | 生成、编译、仿真、工具身份、资源分析、影响和验证报告 |
| 调试 Debug | 已有探针与串口操作、Shell、观察和快照。按板级能力显示实际可用操作 |

代码页的“新建文件”可以将 C 或 Rust 翻译单元加入已有应用。选择“仅创建文件”适合头文件和模块。按 Ctrl+S 保存，按 Ctrl+Shift+B 构建。出现可定位的编译错误时点“转到错误”。源码和配置分开保存。若外部同时编辑，先保留自己的修改，再点文件列表的刷新按钮重新读取。重命名后检查 include 与模块路径。脚本流程和恢复限制见 [ss source](../../docs/APPLICATION_DEVELOPMENT.md)。

时钟页从平台插件读取示例。输入的 CPU 频率、PLL、总线分频、电源等级和等待周期统一经 CLI 校验。HSI 和 PLL 选择只修改草稿，不表明已经上板。其他时钟源和厂商组件在代码页的 hardware.toml 中设置。参考[静态时钟树](../../docs/STM32_PLATFORM.md)及[HAL、LL 和 IOC 接入](../../docs/CONFIGURATION.md)。

## 工作流

1. 新建工程，选择模板和空的目标位置。硬件页选择精确芯片，填入板名与复位参数。在“引脚与外设”选择 IOC 文件，逐项比较上次导入、当前配置和新值。调整保留策略后点“重新比较”。核对文件摘要、时钟和冲突后，点“写入硬件配置”并确认。CLI 复核文件与工程修订，保存合并基线和配置备份，保留 system.toml。
2. 在应用与线程页添加静态入口和端口。新应用先保存，再用“生成入口”补齐尚不存在的单文件应用。复杂多文件和私有设备初始化由开发者实现。
3. 在工程结构点“编辑连接”。由输出拖至输入，或依次选择两个端口。也可以在连接属性中把源切换为 `@主题名`。布局可重新排版并缩放。表单与 TOML 共用 ss draft，语法损坏的文件可在配置源码页修复。
4. 校验并保存。磁盘修订改变时保存会被拒绝，备份在 .ss/backups。Protected 的默认建议值需逐一复查，特别是分区容量和预算。选择 Protected 时自动启用强制选项。不具备所需能力的目标无法选择该模式。
5. 检测工具链，构建或运行仿真，随后查看资源分析和验证结果。实板操作默认为预演。实际烧录、调试及串口会话需确认型号、板卡及每次操作。调试启动本地 OpenOCD 并暂停目标，结束时需停止该会话。Shell 只有在配置了控制台的工程中可用。

在 SDK 根目录用 PowerShell 加载 `. .\scripts\ui-tools.ps1` 后，运行 `node tests/host/studio_viewport.cjs` 和 `node tests/host/studio_buses.cjs` 即可通过合成事件核查画布交互，无需启动窗口。

测试用 --self-test 在独立缓存目录新建工程、编辑真实源码、保存、构建、检查图形化报告并复核映像。不会操作硬件。脚本另在隔离的无头 Edge 上用真实 CLI 操作桌面及窄面板布局。测试资料和截图均位于 D 盘缓存。

## 无头回归

完成 CLI 与界面构建后，在仓库根目录用 PowerShell 7 执行以下命令。测试需要本机 Edge、交叉工具链和仿真环境。

```powershell
. .\scripts\ui-tools.ps1
node tests/host/studio.cjs --cortex-m
node tests/host/studio.cjs --code
```

快速复查可将参数改为 `--review`（界面、Standard 构建与旧结果失效）、`--port-check`（移植检查）、`--budget-trace`（实板预算观测配置和仿真拒绝）、`--impact`（两次 Protected 构建与证据复用）、`--ports`（定长消息）或 `--devices`（分步传输与串口中断）。无头测试运行打包后的网页和真实 CLI，烧录只执行 dry run。桌面 WebView2、VS Code 宿主及实板操作需要另外验证。

## 声明定长消息

选择 Cortex-M 目标，在“应用与线程 → 端口”将数据类型切换为“定长消息”。填写区分大小写的类型名、消息长度（1–512 B）及格式版本（1–65535），收发端三项都要匹配。可用通道为 State、Queue、Buffer。Stream 使用 `u8`。切回标量时会移除长度和版本，并保留相容的通道。

在工程结构点“编辑连接”，选择连线可查看单次发布合计字节数。直连、经主题订阅和共享 State 的每个接收端都按一个消息计，合计上限 1024 B。类型名和版本只标识通信契约，应用仍需约定字段布局、字节序和兼容策略。可从 `protected_records` 模板开始。

## 复查移植配置

在“硬件”页选择“检查移植”。界面调用 `ss port check`，分开显示配置检查、静态适配与实板状态。展开“平台检查项”可核对所需能力、当前启用项、预算定时器和依据文件。“移植变更”只列出移植输入变化及相关复查项。实板核对项需要另行采集证据。未返回能力表的 CLI 显示静态适配 `UNKNOWN`。编辑配置后需要重新检查。

## 读取验证结果

运行模式由 `system.toml` 的 `mode` 决定。Standard 与 Protected 使用相同的“构建”和“复核本次构建”按钮，对应 `ss build` 与 `ss verify`。目标固件在 `.ss/build`，仿真由 `ss test` 写入 `.ss/simulation`。切换目标后请重新读取报告。

“验证结果”页按构建检查、硬件平台、项目假设分组，显示 CLI 返回的每项判据。构建检查的 `PASS` 仅覆盖本次构建要求的证据。硬件延迟、业务逻辑和系统集成条件需要独立验证。某项 `FAIL` 表示判据未满足，`UNKNOWN` 表示缺少证据，`N/A` 表示本配置不涉及。

“读取报告”展示已保存记录。“复核本次构建”会重新检查源文件、工具和映像。更改草稿、重新读报告或复核失败后，界面会移除原有复核标记。外部更改源文件后，请再次复核。烧录前仍需确认目标和操作。

**Verification** uses the mode in `system.toml`. Both modes share the build and verify commands. A build `PASS` covers its listed artifact checks only. Review platform and project assumptions separately. `FAIL` identifies a failed criterion, `UNKNOWN` indicates missing evidence and `N/A` marks an inapplicable check. Re-run **Verify this build** after external changes.

## 查看应用变化

“验证结果 → 分析变更”在输入变化后显示构建前估计，有当前构建时显示链接后结果。先看直接修改、增删的应用，再检查接口、时间与资源影响和全局复查原因。展开“输入与必查项”检查 SDK、生成文件及必须重做的检查。未检测到依赖的应用仍需核对共享资源和集成条件。

构建后重新读报告可以查看链接后结果。复用候选与本次实际复用分列。复用只覆盖条件相同且重新核对的装载占用和静态栈参数，不能推导运行时栈峰值或应用正确性。缺失项保持 UNKNOWN。

## 检查实时性

1. 从 `realtime` 模板创建工程。在“内核”页检查每帧中断与内核开销，再展开停止延迟参数。模板中的数字只用于演示。新建假设采用零占位，须自行填入有依据的上界。
2. 在“验证结果”页选择“验证工程”。可单独检查线程时限、最小供给见证、停止延迟及按预算汇总的执行时间。没有提供的上界保持未知。
3. 选择“复核工程”重放 Lean 证明。选择“验证多架构”或“复核多架构”检查独立的参考情形。修改配置后需要保存草稿并重新验证。CLI 的严格模式见[实时性文档](../../docs/REALTIME.md)。
4. 使用 `m0`、`m0plus`、`m33` 等 CPU 参考模板时，硬件页会说明实际 QEMU 模型。调试页只提供仿真，不开放探针和串口操作。

## 分步传输和串口中断

从 `stepped_io` 模板开始，按实际接线检查“引脚与外设”页。F103、F407 上的 SPI1、I2C1 和 I2C2 支持分步传输。请开启周期节拍、设备权限检查和外设初始化。Protected 会为启用的这些控制器选择分步传输。分步 I2C 不能同时使用 GPIO 脉冲恢复总线。

F103、F407、G474、H743 选择平台提供的 ADC1 或 ADC3，启用初始化后可以选择“分步采样”。该模式需要周期节拍和权限检查，Protected 强制启用。调用 `ss_driver_adc_read` 或 `Device::adc` 返回 `WOULD_BLOCK` 时，由同一线程重试同一通道。

接收中断只能分配给一条已启用的串口。界面按当前平台填入 IRQ，请核对 TX、RX 引脚，并在“资源权限”页为所属应用设置独占读权限。USART2 可同时使用 TX DMA。取消“启动时初始化”会移除该设备的 DMA 路由、接收中断与显式分步选项。配置校验不检查物理接线。实际 I/O 契约见[分步设备接口](../../docs/STEPPED_IO.md)。

## 有线探针

在“调试与串口”里，F407、G474、H743 可选 `cmsis-dap`（DAPLink v2 USB Bulk）或 `stlink`。先核对板卡、芯片容量和供电，再填探针序列号。更换调试器、工程或目标后需重新输入。DAPLink 的“识别预演”只列出计划。“读取芯片信息”在确认后读取 CPU、型号与容量。实际烧录和调试另行确认，烧录会覆盖程序并复位，调试会停核。

[台架用例](../../tests/hardware/README.md)可读取预先约定的测试状态。DMA 只允许在线读取。采集开启 `cycle_trace` 或 `schedule_trace` 的普通固件会短暂停核并恢复，逐节拍记录要求 CMSIS-DAP。预演不访问硬件，采集计划也需通过本地镜像复核。所有实机命令最终由同一套 CLI 与台架脚本执行。

## 应用标志

[SSRTOS 矢量母版](../../website/mark.svg) 以两条黑白 S 交织成六芒星，底色沿用 SSStudio 蓝。桌面与 VS Code 从同一 SVG 打包，官网、离线工程指南也使用此文件。修改图形时保留 128 单位视图、圆角矩形和实色多边形。运行 `scripts/build-vscode.ps1` 重建 Windows 图标、应用和 VSIX，再用 `python tests/host/studio_mark.py --vsix dist/ssrtos-0.1.0.vsix` 比对，重新检查分发清单。
