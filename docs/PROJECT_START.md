# SSRTOS 从空工程到第一份固件

Windows x64 · PowerShell 7.4+ · 已用 `6e9e42a` 工程包和 STM32F407VET6 配置走通。无需接板。

**先看第一部分，再任选一条建项路径。** 让 Agent 操作选第二部分，自己点 SSStudio 选第三部分。两种方式使用相同的工程格式，可以交替使用。这里的“空工程”保留一个能启动的线程，未配置用户外设。上电后不会点灯。

## 一、推荐目录与一般构建流程

### 目录怎么放

建议把工具链、开发软件和项目分开放。下面的路径可以换，工程名建议用英文字母开头，之后只用字母、数字和下划线，最多 48 个字符。创建前只需准备父目录。

```text
D:\Tools\Environment\             编译器、目标库、Lean、QEMU 等工具
D:\Tools\SSStudio\                安装或解压的 SDK 根目录，含 scripts 和 dist
D:\Projects\SensorNode\           一个可独立提交 Git 的工程
├─ hardware.toml                  型号、时钟、内存、引脚、外设和 DMA
├─ system.toml                    模式、应用、线程、调度、通信和权限
├─ blink.c                        minimal 的初始入口，Protected 模板用 client.c
├─ apps\                          自己的应用，项目变大后可按应用建子目录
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

### 先选运行模式

| 目的 | 起步模板 | 可开始修改的位置 |
|---|---|---|
| Standard，先跑通一个线程 | `minimal` 单线程心跳 | `blink.c` 的 `Blink_Run` |
| Protected，使用应用隔离 | `protected_app` 单应用隔离起点 | `client.c` 的 `Client_Run` |
| Protected，评估结果建议紧凑布局 | `protected_small` 小内存应用分区 | `client.c`，保留模板给出的分区与预算 |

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

在完整 Windows SDK 根目录打开 PowerShell，即能看到 `dist\ss.exe` 和 `scripts\env.ps1` 的那层。只需要最短命令时，加载环境后可直接运行 `ss new D:\Projects\SensorNode minimal --mcu STM32F407VET6 --embed-sdk`。下方是带预览的完整流程，两者选一种。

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

$new = @('new', $project, $template, '--mcu', $mcu, '--embed-sdk')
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

此时项目已可构建。只要初始空工程就直接跳到第 3 步。

### 2. 直接修改文件的例子

仅针对刚生成的 **Standard minimal**。用 UTF-8 新建 `apps/heartbeat.c`，放入一个每轮休眠 100 个节拍的线程。默认 1 kHz 时对应 100 ms 的休眠请求，实际唤醒时间还取决于调度。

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

打开工程根目录的 `system.toml`，保留前面的版本、工程名、模式、内核和构建设置。用下面内容替换原有的 `[[apps]]` 和 `[[apps.threads]]` 两段。不要追加第二份。原 `blink.c` 已不在编译清单里，可以先留着对照。没有新增外设，`hardware.toml` 保持原样。

```toml
[[apps]]
name = "heartbeat"
sources = ["apps/heartbeat.c"]

[[apps.threads]]
entry = "Heartbeat_Run"
priority = 8
stack_bytes = 768
```

**Protected 改法**　保留模板中的分区、MPU、权限、线程预算、时间窗、O0、禁 LTO、Lean 和影响检查。在 `client.c` 的 `Client_Run` 中加入有界工作，保留每轮的 `ss_kernel_job_complete()` 及错误处理。不要套用上面的 Standard 配置。需要设备时，先在硬件配置中声明，再给使用它的应用分配权限。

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

> 在 Windows SDK 根目录使用 `dist\ss.exe`，在 `D:\Projects\SensorAgent` 创建 STM32F407VET6 的 Standard 最小工程。预览并核对后使用工程内 SDK。直接编辑应用源码和两份 TOML 中必要的部分，不改生成文件，不覆盖已有工作。用项目的 ss.cmd 校验、构建、复核目标和仿真。返回实际路径、修改文件、Flash 与 RAM、ELF 摘要、未通过或未运行的项目。不要操作实板。

## 三、用 SSStudio 图形界面新建空工程

### 1. 打开软件、检查工具

从开始菜单启动 SSStudio，或双击便携包里的 `dist\SSStudio.exe`。已有项目打开时，先保存，再单击左下角「新建工程」。选「开发环境」，按需检查 Rust 目标库、Arm GNU 工具链、Lean 和 QEMU。新建和编译本例无需探针。

### 2. 选模板和芯片

- **Standard**　进入「工程模板」，搜索 `minimal`，点击「单线程心跳」，核对上方「已选模板」为 `minimal`。不要选 `minimal_led`。再将「目标芯片」设为 `STM32F407VET6`。卡片上的型号是模板默认值，以上方选择框为准。
- **Protected 或不确定芯片能力时**　进入「芯片资料 → 已安装平台」，在「精确料号」输入完整型号或用「直接选择」，点击「评估型号」。选择「新建 Protected 工程」，界面会带回推荐模板及型号。没有这个按钮时先读限制原因。切换模板后重新核对目标。

![在已安装平台评估型号，并选择 Standard 或 Protected](images/project-start-assess.png)

### 3. 指定工程位置

填入工程名称 `SensorGui`。保留「共享 SDK」未勾选，单击「选择父目录并创建」，选择 `D:\Projects`。软件会创建 `D:\Projects\SensorGui` 并打开它。不要重复选择同名子目录。

![核对工程名、已选模板和目标芯片，保持共享 SDK 未勾选](images/project-start-create.png)

### 4. 检查、构建与复核

1. 「硬件」核对 MCU 和时钟。首次保留内部时钟与空外设列表。在「应用 → 应用与线程」核对入口，在「代码 → 源码」编辑应用。修改后先校验并保存。
2. 打开「构建 → 构建」，可以先点「生成」检查配置，再点「构建固件」。在「资源分析」查看 Flash、RAM 和分区。
3. 打开「构建 → 验证结果」，关闭「仿真结果」，点击「复核本次构建」。确认显示「目标镜像」、`IMAGE_CONSISTENT` 和「构建检查 PASS」。
4. 如需仿真，返回「构建」点「QEMU 测试」。再进「验证结果」，确认「仿真结果」已打开，复核这份仿真镜像。启用真实外设后若没有 QEMU 按钮，按界面提示评估所需实板条件。

![SSStudio 构建工作区中的生成、构建固件与 QEMU 测试按钮](images/project-start-build.png)

![复核目标镜像时分别查看构建检查、硬件平台与项目假设](images/project-start-verify.png)

### 5. 把工程交给 Agent 或其他开发者

保存所有改动，交付整个工程目录和实际工具链版本。用「打开已有工程」选择同时包含两份 TOML 的目录。若 Agent 在软件外改了文件，先核对未保存内容，再重载或重新打开工程。不要用旧草稿覆盖磁盘上的新版本。

本页截图来自 `6e9e42a` 打包前端。离线回放使用真实 CLI 和隔离的临时父目录。Standard 与 Protected 的建项、生成、目标构建、QEMU 和两种镜像复核均已通过。未连接开发板，未验证用户的外设或业务逻辑。
