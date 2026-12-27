# SSRTOS 从空工程到第一份固件

Windows x64 · PowerShell 7.4+ · STM32F407VET6 起步工程 · 无需接板。

**先看第一部分，再任选一条建项路径。** 让 Agent 操作选第二部分，自己点 SSStudio 选第三部分。两种方式使用相同的工程格式，可以交替使用。这里的“空工程”保留一个能启动的线程，未配置用户外设。上电后不会点灯。

## 一、推荐目录与一般构建流程

### 目录怎么放

建议把工具链、开发软件和项目分开放。下面的路径可以换，工程名建议用英文字母开头，之后只用字母、数字和下划线，最多 48 个字符。创建前只需准备父目录。

```text
D:\Tools\Environment\             编译器、目标库、Lean、QEMU 等工具
D:\Tools\SSStudio\                便携软件，双击首层 SSStudio.exe
└─ sdk\                           SDK 根目录，含 scripts 和 dist
D:\Projects\SensorNode\           一个可独立提交 Git 的工程
├─ SensorNode.ssrtos              双击打开工程结构，可随工程提交
├─ hardware.toml                  型号、时钟、内存、引脚、外设和 DMA
├─ system.toml                    模式、应用、线程、调度、通信和权限
├─ apps\                          每个应用单独开发，用本地端口收发
│  └─ blink\blink.c                minimal 的入口，Protected 起步模板用 client\client.c
├─ include\                       公共头文件
├─ drivers\                       用户驱动和设备协议
├─ tests\                         用户测试
├─ cubemx\                        IOC 和参考工程，不参与实际编译
├─ ssrtos\                        本工程固定版本的 SDK、源码、CLI 和声明
├─ ssrtos.lock                    SDK 版本与摘要
├─ ss.cmd                         在工程里调用固定版本的 ss
├─ .gitignore / .gitattributes     保留模板生成的 Git 规则
└─ .ss\                           生成代码、编译输出、报告和本地状态
```

- **代码放哪里**　把 C 或 Rust 文件写进相应应用的 `sources`，路径从工程根目录算起。线程的 `entry` 必须与源文件导出的函数名一致。仅复制进 `apps/` 或 `drivers/` 不会自动编译。
- **哪些要提交**　两份 TOML、应用、驱动、测试、头文件、`ssrtos/`、锁文件、启动脚本和 Git 规则一起提交。按需加入有权保存的 IOC，保留 `.ss/ioc/*.json` 合并基线。让生成的忽略规则处理其他 `.ss/` 产物。不要手改 `.ss/generated/`。
- **如何迁移**　默认复制 SDK。整份工程移走后仍需匹配的编译工具。共享 SDK 适合集中管理版本的团队，建项时用 `--shared-sdk`，之后从匹配的 SDK 执行 `ss build <工程目录>`。两种布局的 Flash 占用可能不同，以本工程报告为准。

### 应用与驱动怎样分工

| 谁负责 | 交付物 | 在 SSStudio 里看哪里 |
|---|---|---|
| 应用作者 | `apps/<名称>/` 中的 C 或 Rust、线程入口及输入输出契约 | 「工程结构」点应用看线程、本地端口、源码和连接 |
| 驱动作者 | `drivers/<包名>/` 中的 `driver.toml`、源文件、头文件、许可证和接线要求 | 「驱动与授权」左侧看已注册包的接口和需求 |
| 工程集成者 | 两份 TOML 中的硬件、实例、路由、权限与调度配置 | 右侧核对宿主授权，点「修改授权」编辑 |

应用只使用自己的端口。采样器写 `sample`，滤波器读 `reading`，两端不需要引用彼此的头文件、全局变量或应用 ID。用 `[[connections]]` 直连，或由 `[[topics]]` 登记发布者并按主题订阅。类型、大小和通道必须兼容。应用可分开开发，选择各自的测试替身，最后一起构建固件。监督关系等有意的跨应用依赖需要单独声明。

驱动包和宿主共享内存、权限与应用总预算。需隔离第三方驱动时，给它独立的 Protected 应用和最少授权，业务应用只通过端口取数。核对 MPU 和设备权限检查是否启用。仅把普通源码放入 `drivers/` 不会注册驱动包。`driver.toml` 用于导入，导入后以 `system.toml` 为准。

### 先选运行模式

| 目的 | 起步模板 | 可开始修改的位置 |
|---|---|---|
| Standard，先跑通一个线程 | `minimal` 单线程心跳 | `apps/blink/blink.c` 的 `Blink_Run` |
| Protected，使用应用隔离 | `protected_app` 单应用隔离起点 | `apps/client/client.c` 的 `Client_Run` |
| Protected，评估结果建议紧凑布局 | `protected_small` 小内存应用分区 | `apps/client/client.c`，保留分区与预算 |

**选模式看能否建项，选参考平台看验证范围。** 运行能力分为暂不支持、仅 Standard、Standard + Protected。另看起步配置、独立镜像、同组软件比对与历史实板记录。通用复位适配目前没有 Protected 原生外设授权。实际工程仍需单独检查。

在[离线选型页](STM32_MODES.html)把「代表验证范围」设为「四份设备镜像已比对」，可查本版 81 个原生条目。例如 F407ZGT6 与 F407VET6 的起步软件和四组配置通过了[同组比对](STM32_REFERENCE.md)。可据此复用所列软件检查，具体板子的接线和未选用的功能另行评估。

**换外设后要重新校验。** 以这两款 F407 的 Protected 配置为例，用 `examples/protected_device` 给应用授权 TIM2 可通过 `ss validate`。若改用 TIM5 和 IRQ 50，两款都会报告 `SS205`。这组资源已用于预算中断，应为应用另选定时器。

### 平时怎么构建

在独立工程根目录打开 PowerShell。已有工程从这里开始，不用重新执行 `new`。首次打开终端可加载项目自己的环境脚本。工具不在默认位置时，先将 `$env:SS_TOOLS` 设为本机工具目录，或配置好 PATH。

```powershell
. .\ssrtos\scripts\env.ps1
.\ss.cmd doctor
.\ss.cmd sdk status
.\ss.cmd validate
.\ss.cmd build
.\ss.cmd verify
.\ss.cmd report
```

通常循环是 **改源码或配置 → 校验 → 构建 → 复核 → 读报告**。构建会生成所需代码。要先检查资源分配，可先执行 `.\ss.cmd generate`。任一步失败先修复，不能把上一次留下的 ELF 当成本次结果。

| 看什么 | 在哪里看 |
|---|---|
| 工程实际生效的资源与配置 | `.ss/generated/resolved.json`、`.ss/generated/devices.json` |
| 目标固件和占用 | `.ss/build/firmware.elf`、`firmware.hex`、`firmware.bin`、`report.md` |
| CPU 仿真 | `.ss/simulation/`。与目标固件分开复核，禁止拿仿真镜像上板 |

首次跑通以目标镜像 `IMAGE_CONSISTENT` 和构建检查 `PASS` 为准。硬件平台仍可显示 `UNKNOWN`。如需上板，先确认芯片、探针、启动区、接线和写入范围。**普通 STM32 模板从 `0x08000000` 开始，不能直接刷到要保留引导程序的 G474。** [工具安装](WINDOWS.md) · [启动区检查](SAFETY_MANUAL.md#已有启动程序的板卡)

## 二、Agent 用 ss 新建空工程并直接改文件

### 1. 读取能力，预览工程

在完整 Windows SDK 根目录打开 PowerShell，便携版示例路径为 `D:\Tools\SSStudio\sdk`，即能看到 `dist\ss.exe` 和 `scripts\env.ps1` 的那层。只需要最短命令时，加载环境后可直接运行 `ss new D:\Projects\SensorNode minimal --mcu STM32F407VET6 --embed-sdk --app-folders`。下方是带预览的完整流程，两者选一种。

示例默认 Standard。需要 Protected 时把 `$mode` 改成 `'Protected'`，使用评估结果推荐的模板。找不到所需模式时停止并说明原因，不自动切换。

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. .\scripts\env.ps1
$ss = Join-Path $env:SSRTOS_SDK 'dist\ss.exe'
$project = 'D:\Projects\SensorNode'
$mcu = 'STM32F407VET6'
$mode = 'Standard'
if (Test-Path -LiteralPath $project) { throw '工程目录已存在，请打开它或换一个新目录' }

& $ss doctor
$chip = (& $ss assess --mcu $mcu --json | ConvertFrom-Json).data
$cap = $chip.classification
$cap
if ($mode -eq 'Standard' -and $cap.standard_possible) {
    $template = 'minimal'
} elseif ($mode -eq 'Protected' -and $cap.protected_possible) {
    $template = $cap.protected_template
} else {
    throw "不能按所选模式建项，请检查型号和限制 $($cap.blocker)"
}

$new = @('new', $project, $template, '--mcu', $mcu, '--embed-sdk', '--app-folders')
$plan = (& $ss @new --preview --json | ConvertFrom-Json).data
$plan.hardware_toml
$plan.system_toml
```

核对目标、时钟、可用内存、空设备列表、模式和入口。模板预留的 Flash 窗口可以小于芯片的标称容量。在同一个 PowerShell 会话继续。预览不会创建工程，输入有变就重新预览。

```powershell
if ($plan.mode -ne $mode -or $plan.mcu -ne $mcu -or
    $plan.template -ne $template -or $plan.sdk.layout -ne 'embedded' -or
    -not $plan.review) { throw '预览与预期不符，停止创建' }
& $ss @new --review $plan.review
Set-Location -LiteralPath $project
.\ss.cmd sdk status
.\ss.cmd validate
```

`--app-folders` 仅对支持此布局的模板生效。`ss catalog --json` 中模板的 `app_folders` 为 `true` 时可选。已有平铺工程继续沿用原路径。此时项目已可构建。只要初始空工程就直接跳到第 3 步。

### 2. 直接修改文件的例子

仅针对刚生成的 **Standard minimal**。用 UTF-8 新建 `apps/heartbeat/main.c`，放入一个每轮休眠 100 个节拍的线程。默认 1 kHz 时对应 100 ms 的休眠请求，实际唤醒时间还取决于调度。

```c
#include "ss_kernel.h"

#define HEARTBEAT_PERIOD_TICKS 100u

void Heartbeat_Run(void)
{
    for (;;)
    {
        /* Add one bounded unit of work here. */
        if (ss_kernel_time_sleep(HEARTBEAT_PERIOD_TICKS) != SS_OK)
        {
            return;
        }
    }
}
```

打开工程根目录的 `system.toml`，保留前面的版本、工程名、模式、内核和构建设置。用下面内容替换原有的 `[[apps]]` 和 `[[apps.threads]]` 两段。不要追加第二份。原 `apps/blink/blink.c` 已不在编译清单里，可以先留着对照。没有新增外设，`hardware.toml` 保持原样。

```toml
[[apps]]
name = "heartbeat"
sources = ["apps/heartbeat/main.c"]

[[apps.threads]]
entry = "Heartbeat_Run"
priority = 8
stack_bytes = 768
```

**Protected 改法**　保留模板中的分区、MPU、权限、线程预算、时间窗、O0、禁 LTO、Lean 和影响检查。在 `apps/client/client.c` 的 `Client_Run` 中加入有界工作，保留每轮的 `ss_kernel_job_complete()` 及错误处理。不要套用上面的 Standard 配置。需要设备时，先在硬件配置中声明，再给使用它的应用分配权限。

### 3. 构建、复核和仿真

继续在工程根目录执行。Agent 可用 `--json` 取回结构化结果，同时检查退出码和 `ok`。任一步失败停止后续步骤，报告命令、错误码和相关文件。

```powershell
.\ss.cmd assess
.\ss.cmd validate
.\ss.cmd generate
.\ss.cmd build
$check = .\ss.cmd verify --json | ConvertFrom-Json
$target = $check.data
if (-not $check.ok -or $target.simulation -ne $false -or
    $target.verification.status -ne 'PASS' -or
    $target.image -ne 'IMAGE_CONSISTENT') { throw '目标制品复核未通过' }
$target.elf_sha256
.\ss.cmd report
```

安装了 QEMU 和 Arm GDB、且当前模板允许 CPU 仿真时，再运行下面两条命令。若要验证外部电路或实际 DMA 行为，需另作实板测试。

```powershell
.\ss.cmd test
.\ss.cmd verify --simulation
```

**可直接交给 Agent 的指令**

> 在 Windows SDK 根目录使用 `dist\ss.exe`，在 `D:\Projects\SensorAgent` 创建 STM32F407VET6 的 Standard 最小工程。预览并核对后使用工程内 SDK 和 --app-folders。直接编辑应用源码和两份 TOML 中必要的部分，不改生成文件，不覆盖已有工作。用项目的 ss.cmd 校验、构建、复核目标和仿真。返回实际路径、修改文件、Flash 与 RAM、ELF 摘要、未通过或未运行的项目。不要操作实板。

## 三、用 SSStudio 图形界面新建空工程

### 1. 打开软件、检查工具

**便携版**完整解压后双击首层 `SSStudio.exe`。把工程目录、`.ssrtos` 或任一配置 TOML 拖到程序上也能打开。安装版从开始菜单启动，原版 Windows SDK 的程序在 `dist\SSStudio.exe`。

**双击工程**时，先在便携目录运行一次 `Associate.cmd`。新工程自动带有同名文件，例如 `SensorNode.ssrtos`。以后直接双击就能看到工程结构。旧工程先打开 `system.toml` 或 `hardware.toml`，到「TOML」页点「生成 .ssrtos」，也可以用新版本 `ss entry D:\Projects\SensorNode`。入口只标识同目录的两份配置，工程整体移动或改名后仍有效。移动的是便携软件时，请在新位置再运行一次 `Associate.cmd`。

启动页可直接「打开已有工程」或「新建工程」。要建项先点「新建工程」。已有项目打开时，先保存，再单击左下角「新建工程」。选「开发环境」，按需检查 Rust 目标库、Arm GNU 工具链、Lean 和 QEMU。新建和编译本例无需探针。

### 2. 选模板和芯片

- **Standard**　进入「工程模板」，搜索 `minimal`，点击「单线程心跳」，核对上方「已选模板」为 `minimal`。不要选 `minimal_led`。再将「目标芯片」设为 `STM32F407VET6`。卡片上的型号是模板默认值，以上方选择框为准。
- **Protected 或不确定芯片能力时**　进入「芯片资料 → 已安装平台」，在「精确料号」输入完整型号或用「直接选择」，点击「评估型号」。选择「新建 Protected 工程」，界面会带回推荐模板及型号。没有这个按钮时先读限制原因。切换模板后重新核对目标。

![在已安装平台评估型号，并选择 Standard 或 Protected](images/project-start-assess.png)

### 3. 指定工程位置

填入工程名称 `SensorGui`。勾选「每个应用一个目录」，保留「共享 SDK」未勾选，单击「选择父目录并创建」，选择 `D:\Projects`。软件会创建 `D:\Projects\SensorGui` 并打开它。不要重复选择同名子目录。

![核对工程名、已选模板和目标芯片，保持共享 SDK 未勾选](images/project-start-create.png)

### 4. 检查、构建与复核

1. 打开项目后先看到「工程结构」。点应用名检查线程、端口和源码。转到「硬件」核对 MCU 和时钟。首次保留内部时钟与空外设列表。在「应用 → 应用与线程」核对入口，在「代码 → 源码」编辑应用。修改后先校验并保存。
2. 打开「构建 → 构建」，可以先点「生成」检查配置，再点「构建固件」。在「资源分析」查看 Flash、RAM 和分区。
3. 打开「构建 → 验证结果」，关闭「仿真结果」，点击「复核本次构建」。确认显示「目标镜像」、`IMAGE_CONSISTENT` 和「构建检查 PASS」。
4. 如需仿真，返回「构建」点「QEMU 测试」。再进「验证结果」，确认「仿真结果」已打开，复核这份仿真镜像。启用真实外设后若没有 QEMU 按钮，按界面提示评估所需实板条件。

![SSStudio 构建工作区中的生成、构建固件与 QEMU 测试按钮](images/project-start-build.png)

![复核目标镜像时分别查看构建检查、硬件平台与项目假设](images/project-start-verify.png)

### 5. 改 TOML，让新应用出现在图中

下面另用 `components` 模板，有一个 C 发布者和一个 Rust 订阅者。保持第一份空工程不变。在 SDK 环境中创建新的独立工程，或在 SSStudio 选择同名模板。

```powershell
ss new D:\Projects\DataChain components --mcu STM32F407VET6 --app-folders --embed-sdk
```

在 SSStudio 打开 `DataChain/system.toml`。用外部编辑器把下一段完整追加到这份 `system.toml` 末尾并保存。只追加一次。`logger` 没有设备权限，读一个本地 `u32` 队列。它通过主题订阅，原来的直连 `State` 保留。

```toml
[[apps]]
name = "logger"
sources = ["apps/logger/main.c"]
threads = [{ entry = "Logger_Run", priority = 12, stack_bytes = 1024 }]
ports = [{ name = "reading", direction = "Input", data_type = "u32", accepts = ["Queue"] }]

[[topics]]
name = "samples"
source = "sensor.sample"

[[connections]]
from = "@samples"
to = "logger.reading"
channel = "Queue"
capacity = 4
overflow = "reject"
```

1. 回到「工程 → 工程结构」。没有待保存修改时，结构和授权两页会自动重新读取磁盘。其他页面提示后用 `Ctrl+R`，先保留需要的修改。直接在 SSStudio 的 TOML 页编辑时，点「校验」和「保存」，再回到「工程」。配置语法错误时会定位到原文。
2. 点 `logger` →「生成入口」，核对所有待创建文件，再确认。或在工程目录先运行 `.\ss.cmd scaffold`，再运行 `.\ss.cmd scaffold --apply`。只补缺失且可确定的单源入口，不覆写已有文件。出现节点只说明配置已经登记，编译仍需实际源码。
3. 把处理逻辑写进 `apps/logger/main.c`。生成的入口只提供循环和休眠。使用 `ss_app_port_read_try(SS_PORT_READING, &reading)` 读取本地端口，`reading` 的类型为 `SsSample`。可参考工程包内 `community/structure/logger.c`。示例只在内存保留最新观测值。
4. 点连线查看方向、容量与队列满策略。滚轮在指针处缩放，左键拖空白处或按住右键拖动平移。拖标题移动节点。点击百分比或在画布按 `0` 显示全图，点「自动布局」重新排版。
5. 要改动时点同一画布的「编辑连接」。从输出拖到输入，或依次点两个端口。点「返回查看」保留草稿，确认后再保存。这里的队列最多容纳 4 项，满时拒绝新消息。图形位置只影响浏览，不修改源文件。修改配置后重新校验、构建和复核。

当前版本把消息总线放在画布下方。每个 `[[topics]]` 一条横线，应用向下发布、向上接收。点击 Bus 查看参与应用。要增加订阅，在「编辑连接」中从横条右端的「订阅」拖到输入端。点对点连接保留在应用之间。

下图记录的是早期界面，数据流仍适用。新版用下方横条取代主题卡片，连接编辑并入工程结构。

![DataChain 的采样值直达滤波器，同时通过主题送入记录应用的队列](images/project-start-structure.png)

### 6. 核对 Protected 驱动的授权

如需三个已接好的示例，在完整 SDK 根目录运行下面命令。需要 Python 3.11+，请选一个尚不存在的输出目录。`--verify` 会构建并运行 QEMU，可省略它只生成示例、检查配置。

```powershell
python .\scripts\prepare-structure.py D:\Projects\MapExamples --verify
```

**先看 `PortPair`。** 这是 STM32F407VET6 的 Protected 示例。左边的 `meter` 承载驱动包 `counter`，仅有 TIM2 端点 0 的读授权。右边的 `client` 只读本地端口 `reading`，无需知道发送方、驱动和设备。两边各有 16 KiB Flash、16 KiB RAM 和独立的 45 tick 应用预算，每 120 tick 补充。源码分开开发，最后由集成者用 `system.toml` 连接并统一构建。

点 `meter` 查看应用源码和驱动包源码，点 `client` 对照授权数量。点连线检查 `State` 只保留最新计数。仿真核对前两次交付的序号与代数，不校准物理计时器。目标工程的业务应用在读取失败时保留上次值。实际项目应显式处理无数据和过期状态。

![PortPair 的驱动应用拥有一项设备授权，业务应用通过本地端口读取最新值](images/project-start-owner.png)

**再看故障隔离。** 打开 `CounterGuard`，选择「工程 → 驱动与授权」并筛选 `heartbeat`。驱动 `counter` 请求 TIM2 的端点 0 只读，右边的授权 #1 恰好覆盖。`supervisor` 只监督 `untrusted` 并接收心跳，无权读取 TIM2。相同驱动直接登记给它会收到 `SS339`。这个示例沿用 STM32F407VGT6 的 `protected_device` 配置，仿真预期包含一次访问故障。它的高地址分区超出 F407VE 标称容量，请勿直接烧录到 VE 板。

![CounterGuard 并排显示计时器驱动声明的接口、所在应用的真实配置与静态预算](images/project-start-drivers.png)

设备授权可规定读、写、配置、管理、复位与 DMA，按设备和端点范围限制。配置、管理和复位还需独占。每种外设只支持其中适用的操作。设备授权、端口路由、监督目标、Shell 控制、内存分区与时间预算分别检查。普通 Standard 工程可能没有启用 MPU 或设备权限检查。详见[设备权限](DEVICE_PERMISSIONS.md)及[驱动包](DRIVER_PACKAGES.md)。

### 7. 把工程交给 Agent 或其他开发者

保存所有改动，交付整个工程目录和实际工具链版本。用「打开已有工程」选择同时包含两份 TOML 的目录。若 Agent 在软件外改了文件，先核对未保存内容，再重载或重新打开工程。不要用旧草稿覆盖磁盘上的新版本。

页面截图来自本版 SSStudio，离线测试使用真实 CLI 和临时工程。文件选择器由测试桥接。QEMU 使用 CPU 模拟平台，不能据此断言板上外设或产品时序已通过验证。
