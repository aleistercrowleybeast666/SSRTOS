# SSRTOS V0.1 开发版验收

> 本页与离线仪表板保留旧版负载和原始判据。当前能力、适用配置与复验入口见[工程报告](acceptance/ENGINEERING.md)。

在解压目录中用浏览器打开 [REVIEW.html](REVIEW.html)。页面离线工作，可以切换 39 个裁剪配置和两块 M4 的实测记录，拖动滑块查看各轮的原始周期数。若直接在 GitHub 阅读，下面的表格和链接可独立使用。

## 从三个模板开始

|模板|在 SSStudio 中如何查看|核对重点|
|---|---|---|
|[minimal](../examples/minimal)|构建后打开“资源分析”，展开字节明细|F407 的 HEX 有效内容 2,484 B，ELF 装载 2,508 B，BIN 2,512 B。RAM 预留 2,704 B，扣除 768 B 应用栈后为 1,936 B|
|[control_loop](../examples/control_loop/README.md)|仿真后查看日志|两个应用通过状态端口组成模拟闭环。检查 128 次输出，两个线程均出现，最后为 `RESULT 0 FAULTS 0`|
|[services](../examples/services/README.md)|仿真后查看日志，再看“系统服务”和“应用连接”|49 次 Shell 调用，覆盖参数权限、工作队列、日志、追踪、看门狗、停止与重启。错误请求的返回值也是自检的一部分|

工程包内直接运行 `dist/SSStudio.exe`。从已编译的源码树运行 `tools/studio/out/SSStudio.exe`。可用右上角按钮切换语言和深浅主题。选择模板并在新目录创建副本即可修改，原始示例保留作对照。

[全部示例的构建和仿真结果](EXAMPLE_RESULTS.md)按模板列出适用模式、默认芯片、镜像大小和自检范围。

## 如何读数字

- [轻量化](FOOTPRINT.md)　F407 最小模板的 HEX 有效内容从 2,932 B 减至 2,484 B，RAM 预留从 5,272 B 减至 2,704 B。主要节省来自可选的精简异常栈。线程栈和异常栈的安全余量需按自己的中断与负载确认。[39 组功能成本](../tests/performance/results/size.md)均含应用、向量表和启动代码。
- [1 kHz 模拟闭环](CONTROL_LOOP.md)　在 16 MHz 的 F407 和 G474 上，优化后控制计算各 32 次，最大观测值为 2,687 和 3,040 周期，约 168 和 190 µs。每毫秒含两个 500 µs 窗口。同一镜像相隔约一小时的两次读取，各新增 3,635,714 和 3,606,345 轮，累计状态复算一致。后一次读数没有新增周期样本。该例与[每 80 ms 运行一次的双任务样例](JOB_MEASUREMENTS.md)分别计时。
- [后台校验负载](SERVICE_LOAD.md)　250 Hz 控制和候选固件校验共享 CPU。两块板分别采集 1,024 个节拍，各 256 次释放都落在预期窗口。计时从 SysTick 入口采样到线程选择，不能当作完整任务用时。
- [系统服务](SERVICES.md)　另有 [telemetry](../examples/telemetry/README.md) 和 [firmware_check](../examples/firmware_check/README.md)。前者在 RAM 中运行 IPv4/UDP 回环和 FAT16 文件读写，后者验证分块接收、取消、拒绝错误候选及签名校验。未连接外部网络或 SD 卡，未安装候选固件。

## 不连接开发板的复查

用 Python 3.11 或以上版本执行 `python scripts/check-review.py --records-only`，可从已有文件复算验收页并核对示例清单，不需要固件工具链。

要实际构建和运行三个模板，请使用 Windows 工程包和已安装的[工具链](WINDOWS.md)。在解压目录执行下面的命令。若使用源码树，先按[快速开始](../README.md#快速开始)构建 CLI 和独立检查器。

```powershell
. .\scripts\env.ps1
python scripts/check-review.py
```

默认检查在临时目录创建 `minimal`、`control_loop` 和 `services`。分别生成目标与仿真镜像，复核 ELF 和 BIN 并检查仿真的结束条件。看到 `PASS review  3 fresh projects` 表示三个工程均通过。追加 `--all-services` 可同时构建并测试 `telemetry` 和 `firmware_check`。

脚本保留原示例和用户工程。探针识别只生成计划，不连接实物。模板副本改名为 `Check_模板名`，报告使用新镜像的实际字节数。更换名称、编译器、路径或应用配置都可能改变结果。

需要匹配实板布局时，按[Windows 工程包说明](WINDOWS.md)导出三款 STM32 的九个 Standard 工程。每个工程都附带源码、两份配置、编译好的目标镜像和资源报告。

## 这轮的边界

这里验收的是 Standard 开发体验。实测最大值不构成已证明的 WCET。F407、G474 早先的 12 小时测试与本次控制镜像不同。H743 原测试出现过计数回退，后续[独立观察](ENDURANCE.md)单独计时。详细记录见[测试报告](TEST_REPORT.md)。

[Protected](PROTECTED.md) 使用 `--protected-dev` 构建带 MPU 的开发镜像，保留 `PROTECTED_DEV_UNVERIFIED` 标记。正式 Protected 仍由 SS403 拦截。当前验收不含正式放行或功能安全认证。
