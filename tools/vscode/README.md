# <img src="media/logo.png" alt="" width="32" height="32" align="absmiddle"> SSRTOS Studio for VS Code

在命令面板运行 `SSRTOS: 打开工程结构` 浏览应用与主题。`SSRTOS: 查看驱动与授权` 核对包需求与宿主权限，`SSRTOS: 编辑应用连接` 在同一画布进入路由编辑。滚轮以指针为中心缩放，左键拖空白处或右键拖动平移。点比例可显示全图，拖标题可移动应用。底部 Bus 对应 `[[topics]]`，从“订阅”拖到应用输入即可接入。“返回查看”保留草稿，保存才会写回文件。支持独立应用目录的模板默认按 `apps/<应用名>/` 新建。保存两份 TOML 时，干净的结构或授权页自动同步。存在草稿时先保留改动，再重新载入。

面向 SSRTOS V0.1 的 TypeScript 扩展。使用与独立 SSStudio 相同的配置组件，通过 `ss` 处理两份 TOML、校验、生成、构建、仿真和证据复核。

## SDK 悬浮帮助和补全

C 调用按 `ss_` 补全，Rust 支持 `ss::`、`ss::comm::Block::` 和 `ss::driver::Device::` 等路径。生成的设备句柄可直接输入 `HANDLE_TIM1.` 或 `HANDLE_USART2.` 查看对应设备的方法。补全只替换点号后的方法名，筛选按控制器类型进行。是否已授权、实际启用的功能和引脚以工程校验为准。

例如，`HANDLE_SPI1.` 可补全 `spi_start`，`HANDLE_I2C2.` 可补全 `i2c_start`。两个控制器均可补全 `bus_poll_try` 和 `bus_cancel`。ADC 使用分步采样时，在 `Device::adc` 返回 `WOULD_BLOCK` 后由同一线程重试同一通道。串口接收中断配合 `uart_read_try`，配置步骤见 [SSStudio](../studio/README.md#分步传输和串口中断)。

打包时检查 C 头文件、Rust 公开包装器及接口文档，帮助内容可以在未信任工作区离线读取。工程生成的专属命令与初始化函数按各项目的生成文件查阅。

配置面板与桌面版共用蓝色界面。右上角可以即时切换语言和深浅主题，导航栏支持折叠。VS Code 用扩展用户状态记录偏好，不向工作区添加设置文件。此设置只改变 SSStudio 配置面板，VS Code 自身界面和命令面板使用各自的语言与主题。

## 安装

在扩展视图选择“从 VSIX 安装”，指定 SDK 的 dist/ssrtos-0.1.0.vsix。SDK 需保留完整目录。在用户设置中将 ssrtos.sdkPath 设为绝对路径，或在启动 VS Code 前设置 SSRTOS_SDK。Windows 默认查找 D:\SSRTOS。ssrtos.toolRoot 默认读取 SS_TOOLS，Windows 默认 D:\Tools\Environment。使用 dist 下的 ss.exe 或本地 target/debug/ss.exe。使用前运行 SSRTOS 的“检查工具链”。

## 开发

* 打开工程文件夹，或执行“SSRTOS 新建工程”。多个工程并存时可从当前文件、资源管理器右键或“选择工程”进入。
* 在两份 TOML 中键入字段、模式或表片段。内置轻量语法适用于 SSRTOS 配置，`ss-app`、`ss-port`、`ss-record`、`ss-link` 提供常用片段。`ss-record` 插入带版本和长度的定长消息端口，收发端字段须一致。在受信任的本地工作区，编辑中和保存后通过同一 CLI 获取诊断。可关闭 ssrtos.validateOnSave。
* 在 C 或 Rust 中通过 ss_ 或 ss:: 获取提示。打包时从实际 SDK 提取声明和说明，不能代替编译器对类型、链接和权限的检查。
* 工作台页面用于配置硬件、IPC、端口连接、授权和时间等。切换或关闭前先保存草稿。若外部修改导致版本冲突，在“配置源码”页重载。工作台按[五个入口](../studio/README.md#五个工作区)组织。普通文本编辑器中有未保存的工程 TOML、C、Rust、头文件或 IOC 时，请先保存。工作台修改和构建均经过 CLI，工程内的编译错误可以在问题列表和代码页定位。
* 构建、生成代码、运行仿真和复核命令输出到 SSRTOS 通道。Standard 和 Protected 均按 `system.toml` 的模式执行 `ss build`、`ss verify`、`ss test` 与 `ss flash`。烧录、调试、串口命令先取得预演并进入调试页。实际连接仍需确认板卡、探针或串口以及操作内容。
* 受限工作区只提供静态提示，不启动工具链。不要构建来源不明的 SDK 或工程。VSIX 不附带编译器和目标库。

工作台“验证结果”页单列构建、平台与项目假设。构建提示中的 `PASS` 仅覆盖当前固件的构建检查。`FAIL`、`UNKNOWN`、`N/A` 分别表示未通过、证据不足、不适用。打开报告读取 `.ss/build/report.md`，仿真证据保存在 `.ss/simulation`。外部修改后请重新执行复核，详细规则见 [SSStudio](../studio/README.md#读取验证结果)。

重新打包运行 `scripts/build-vscode.ps1`。宿主与安装验收运行 `scripts/check-vscode.ps1`，采用临时用户数据和独立扩展目录。两条命令可指定相同的 `-OutputDirectory target/stage/dist`，避免覆盖已有分发件。

## 实时性

在 C 中输入 `ss_kernel_thread_meter`，或在 Rust 中输入 `ss::meter`，可查看预算计数接口。该接口限支持它的 Protected 实板目标，返回已结算区间的计数和观测峰值。当前执行区间尚未结算，观测峰值不能作为 WCET。

工作台“验证结果 → 分析变更”分别列出直接修改、增删的应用、接口与资源时间影响。输入变化时显示构建前估计，构建后可查看链接后的复用记录。复用仅限经过复核的装载占用和静态栈参数。共享资源、最终映像和要求的 Lean 检查仍需执行。

在工作台“内核 → 采样与调度记录”或 `system.toml` 设置 `kernel.budget_trace`，默认关闭。此 TIM5 观测只用于 F407、G474、H743 的 Protected 实板，须使用主 SRAM 并关闭 DCache，额外占用 16,480 B 内核 RAM。通过 SWD 读取 512 个连续计费区间及屏蔽段，仿真返回 SS512。

命令面板和工作台“验证结果”页均提供实时性入口。命令使用当前磁盘配置。可先通过“内核”页编辑 `kernel.latency`，再保存并运行。

| 命令 | CLI |
| --- | --- |
| SSRTOS 验证实时性假设 | `ss realtime <project>` |
| SSRTOS 复核实时性证据 | `ss realtime <project> --check` |
| SSRTOS 验证多架构假设 | `ss realtime <project> --matrix` |
| SSRTOS 复核多架构证据 | `ss realtime <project> --matrix --check` |

执行成功表示已检查报告中列出的命题。时限和停止延迟的结果分别查看。来源不完整时会显示“尚未证明”。多架构表给出参考时钟和中断假设下的不动点及停止上界。范围详见[实时性文档](../../docs/REALTIME.md)。

## DAPLink

在受信任工作区运行“SSRTOS DAPLink 芯片识别预演”，会为有识别配置的 F407、G474 或 H743 打开调试页并选中 `cmsis-dap`。烧录和调试命令跟随该工程已打开工作台的探针选择。预演不会连接设备。每次实机操作仍需在调试页指定探针序列号并确认目标。台架状态、性能采样和逐节拍记录的操作与 [SSStudio](../studio/README.md) 共用。

## 许可

自研扩展采用 MIT。包内 [LICENSE.txt](LICENSE.txt) 同时保留 esbuild 的原始声明。用户应用可采用自己的许可。
