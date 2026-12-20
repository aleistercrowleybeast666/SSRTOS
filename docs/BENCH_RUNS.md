# 重复台架实验与观察重试

[bench.py](../tests/acceptance/bench.py) 每次接收一块板、一个定版用例、一支指定 CMSIS-DAP 探针和一个新运行编号。默认只做离线计划。命令不会自动选板，也不会修改 [历史结果](../tests/hardware/results) 或[验收索引](../tests/acceptance/ledger.json)。

|板卡参数|执行时必须给出的确认值|
|---|---|
|`f407ve`|`STM32F407VET6@SWD-HSI`|
|`g474rc`|`STM32G474RCT6@SWD-HSI`|
|`h743zi`|`STM32H743ZIT6@SWD-HSI`|

## 离线计划

在 SDK 根目录运行。源码树要先构建 `ss` 和 `ss-verify`，Windows 工程包从 `dist` 取用。`$serial` 由使用者设为已核对的探针序列号。编号用 1 至 48 位小写字母、数字、下划线或连字符，首字符须为字母或数字，不能写入探针号。

```powershell
. .\scripts\env.ps1
$serial = Read-Host 'CMSIS-DAP serial'
python tests/acceptance/bench.py f407ve boot --run-id boot-01 --probe $serial
```

缺少目标构建时会显示 `artifact UNKNOWN`。准备并核对工程后再看一次计划。重新运行 `prepare.py` 会重新生成相应的台架输入。请把自定义工程放在其他目录。

```powershell
python tests/hardware/prepare.py f407ve boot
if ($LASTEXITCODE) { throw 'Fixture preparation failed' }
ss build target/boards/f407ve-boot
if ($LASTEXITCODE) { throw 'Firmware build failed' }
ss verify target/boards/f407ve-boot
if ($LASTEXITCODE) { throw 'Artifact check failed' }
python tests/acceptance/bench.py f407ve boot --run-id boot-01 --probe $serial
```

`PLAN` 只说明本地计划。带镜像的计划列出当前 ELF 的 SHA-256。核对目标、用例、模式和摘要，执行前请保持工程不变。可在执行命令中附加 `--expect-elf $digest`，其中 `$digest` 取自上一次计划显示的 64 位小写十六进制摘要。指定后若两次调用之间镜像发生变化，会在接触硬件前拒绝。`python tests/acceptance/bench.py --help` 列出当前支持的短测用例。普通镜像与 Protected 镜像都由生成的 `system.toml` 决定。此入口限于无外部引脚的定版夹具，外接设备和长时间耐久实验沿用各自的台架方案。

## 经授权的实板执行

确保供电稳定、功率负载和外接设备隔离、探针与板卡一一对应，允许覆盖镜像涉及的内部 Flash 扇区。再次核对板型丝印与确认值。保持同一探针只被一个程序占用。该入口对同一工作区中的同一探针加进程锁，无法协调单独运行的 OpenOCD、其他 SDK 目录或旧入口。

```powershell
python tests/acceptance/bench.py f407ve boot --run-id boot-01 --probe $serial --confirm STM32F407VET6@SWD-HSI --execute
```

执行复用 [accept.py](../tests/hardware/accept.py) 的夹具比对与等待策略，以及 [runner.py](../tests/hardware/runner.py) 的制品复核、CPU 与芯片识别、保护状态和读回检查。仅对该次子进程传入预期 ELF 摘要，实际 SWD 操作前检查已复核镜像仍与计划相同。G474RC 只在首 128 KiB 的共同范围内编程。读出的额外容量不用于扩大固件范围。

普通读数可用 `--seconds` 设置两组采样间的请求间隔，允许 0.25 至 120 秒。`--halt-check` 会临时暂停 CPU 读取快照，不能据此认定持续运行。`cycles` 本身会短暂停核，`observer` 走 SSD1 读取与独立解码。`quota` 新烧录后等待 6 秒。支持 `io_trace`、`lock_trace`、`adc_trace` 的版本等待 12 秒，仍需核对实际轨迹是否完成。

## 只重试观察

若程序校验已通过，后续采样失败，可用新编号引用最初烧录的编号。先执行计划，再按实际板卡确认。即便只观察也需要 `--execute`。

```powershell
python tests/acceptance/bench.py f407ve boot --run-id boot-02 --probe $serial --observe-only boot-01
python tests/acceptance/bench.py f407ve boot --run-id boot-02 --probe $serial --observe-only boot-01 --confirm STM32F407VET6@SWD-HSI --execute
```

重试核对原始烧录回执、探针、板卡、用例、配置、ELF、装载段和封存记录，再读取目标并核对镜像内容。它不会调用烧录动作、自动切换目标或覆盖前一次失败。原烧录没有完整成功回执、镜像或封存记录改变时，停止重试。断电、重启、暂停或两次观测之间的行为均不能从一次重读推断。若工具超时，请先确认板卡和调试器状态。

## 结果与范围

每次显式执行独占 `target/bench-runs/<run-id>/`。重复编号、路径重定向、旧记录不匹配或预检缺少必要文件都会停止。执行中断可能只留下部分私有文件，请保留原目录并换用新编号。

- `raw/` 保存参数、原始输出、探针身份、受检的烧录回执和可用的失败详情。此目录仅供本机排查，不应进入 Git 或公开包。
- `public.json` 是待复核的脱敏候选。成功记录包含实际模式、镜像与配置摘要、观测和来源摘要。`source.inputs` 对 `evidence.json` 的 `inputs` 以 Python JSON 按键排序、无额外空格的格式计算 SHA-256。自动过滤不能替代人工检查。公开前需核对源码提交、运行条件和记录边界。
- `PASS` 要求制品一致、板卡与探针匹配、观测通过，并经 [replay.py](../tests/acceptance/replay.py) 复核当前夹具判据。`FAIL` 表示已返回的数据未通过判据。`UNKNOWN` 表示工具退出、超时或文件等问题使本次结果不足。两种未通过情形都保留失败阶段并返回非零。它们不能被后一次的结果替代。
- 本入口不自动授予时间上界、环境适应性、长期连续运行或项目集成结论。`target` 下的本地记录不自动分发。

旧 `tests/hardware/accept.py` 仍可查看兼容计划。它在整批首次烧录前检查历史目标和归档冲突，`record.py` 也拒绝覆盖。新实验请使用独立编号入口，避免复用老式固定文件名。

主机回归用 `python tests/host/bench_runs.py`。它在临时目录使用合成 ELF、公开样本的字段形状和模拟进程，检查预演、冲突、路径脱敏、错误回执、只观察重试、并发锁和独立快照复核路径，不运行板上程序。

## 使用已交付的 Protected 数据流示例

[三板示例短测](acceptance/PIPELINE.md)使用单独的[脚本](../tests/acceptance/pipeline_bench.py)。仅限原始 `pipeline` 工程。通用工程的开发、烧录与调试仍用 `ss`。脚本要求构建源码、配置、参考目录和实际输出完全匹配。更改应用后请从工程重新生成验证资料，不能沿用这个示例的结论。

在同版 SDK 根目录加载环境并核对示例包。下面以 F407 为例，`$project` 指向[工程包](WINDOWS.md)解出的完整目录。预检会读取应用 ELF 的局部符号地址，但不会访问探针。使用本机确实对应所选芯片的探针号，编号每次执行都要不同。

```powershell
. .\scripts\env.ps1
$project = 'D:\Projects\SSRTOS-0.1.0-protected-boards\STM32F407VET6\pipeline'
$serial = Read-Host 'CMSIS-DAP serial'
ss build $project
if ($LASTEXITCODE) { throw 'Build failed' }
ss verify $project
if ($LASTEXITCODE) { throw 'Verification failed' }
$selection = @('--board','f407ve','--project',$project,'--probe',$serial)
$plan = python tests/acceptance/pipeline_bench.py @selection --run-id demo-01 | ConvertFrom-Json
if ($LASTEXITCODE -or -not $plan.dry_run) { throw 'No valid offline plan' }
$plan
Get-FileHash "$project\prebuilt\firmware.elf"
```

核对芯片、预检结果 `expected_elf` 与独立保存的摘要。只有获准覆盖对应扇区、确认稳定供电、已隔离负载和外部设备后，才运行下面的实际操作。第一条 Python 命令会调用 `ss flash`。第二条只使用同一支探针的首次烧录回执和同一目标镜像。两轮都用 SWD 短暂暂停并恢复 CPU，不能用于测量最坏时间或证明连续运行。

```powershell
$live = @('--confirm','STM32F407VET6@SWD-HSI','--expect-elf',$plan.expected_elf,'--execute')
python tests/acceptance/pipeline_bench.py @selection --run-id demo-01 @live
if ($LASTEXITCODE) { throw 'Check the first attempt before proceeding' }
python tests/acceptance/pipeline_bench.py @selection --run-id demo-02 --observe-only demo-01 @live
```

G474 和 H743 请同时更换芯片目录、`--board`、`--confirm`、探针编号及运行编号，重新获取预检结果。确认值见本页开头。保留第一次失败的目录，只有确实写入并验证的首次回执可用于复查。`target/bench-runs` 下的本地原始文件可能含探针标识，公开复现时使用[精简记录](../tests/acceptance/validation/pipeline.json)。

### 最小工程心跳

[心跳报告](acceptance/MINIMAL.md)使用同一套离线预检、执行确认和单独复读流程。替换上文中的脚本为 [minimal_bench.py](../tests/acceptance/minimal_bench.py)，工程目录改为 `SSRTOS-0.1.0-boards\STM32F407VET6\minimal`。另用新的运行编号，例如 `heart-01` 和 `heart-02`。重新执行 `ss build`、`ss verify` 并取得该工程自己的预检值。第二轮使用 `--observe-only heart-01`。不要沿用其他镜像的摘要或回执。

此专用脚本只允许复现实验中核过的芯片修订、[源码和制品](../tests/acceptance/validation/minimal_inputs.json)。其他板卡可使用普通工程流程。最小镜像没有应用输出引脚，观察 `heartbeat`，不用连接 LED。两次停核读取之间让 CPU 运行约 1,650 ms，单对增量应在 2 至 6 以内，两个副本必须相同。实际操作只会写入明确指定的目标。若要恢复 `pipeline`，按上一节重新预检并以独立编号写回原工程，再核对它自己的读回、均值和故障状态。上板记录不证明持续运行。
