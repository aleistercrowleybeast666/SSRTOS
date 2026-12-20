# 主机、仿真与模型检查

[验收导航](README.md) · [完整清单与输出摘要](../../tests/acceptance/validation/host.json) · [复查操作](../../tests/acceptance/README.md)

共有 89 次命令执行，85 次 PASS，4 次 FAIL。每条命令选开始时间最晚的一次，64 个不同检查的当前统计为 PASS 64 · FAIL 0 · UNKNOWN 0 · N/A 0。无实物探针操作。

工作区 Rust 测试 261 项通过、0 项失败、0 项忽略。Clippy 使用所有工作区成员、target 类型和功能，警告作为错误处理。平台专项本轮限 Cortex-M。移植静态套件分析了 71 份 Rust 文件。类型、链接与反例的范围见[移植自检](../PORT_STATIC.md)。

## 历次失败

| 检查 | 开始时修订 | 原结果 | 原因及处置 | 复测 |
| --- | --- | --- | --- | --- |
| H03 | `b73ef8ea3a` | FAIL | 把新填充段并入 IRQ 尾部，独立核对汇编函数边界及实现。 | PASS |
| H04 | `b73ef8ea3a` | FAIL | 同一静态判据在反例套件中提前中断。修正后重跑。 | PASS |
| H08 | `b73ef8ea3a` | FAIL | 合成轨迹和监督记录的注入时刻不同。修正配对并增加错开一拍的反例。 | PASS |
| H60 | `22cb546db4` | FAIL | 旧测试访问 SSJ1 不存在的字段。改用原格式的两个布尔值，补充冲突和错误类型反例。 | PASS |

表中四次为本次批量主机检查的命令失败。先前 UI 导航超时、严格路径比较、实板失败和读回异常另列，不纳入命令成功计数。

## 模型与实现

本机有缓存。此次 `lake build` 与四项对照共约 31 秒，使用 Lean (version 4.19.0, x86_64-w64-windows-gnu, commit 6caaee842e94, Release) 和 rustc 1.90.0 (1159e78c4 2025-09-14)。时间是本次主机运行记录，不代表从零安装或每个 Protected 工程的生成耗时。

| 模型 | 对照对象 | 本次输入和结果 | 证明或测试的界限 |
| --- | --- | --- | --- |
| [计费](../../tests/acceptance/validation/meter_model.json) | Meter 与计时状态机 | 3627 步一致 | 授权、切换、补充。未覆盖实际硬件中断传播 |
| [日历](../../tests/acceptance/validation/calendar_model.json) | Wall、Meter、Schedule | 4992 步 × 16 字段一致 | 补推进和中间事件。不能观察漏一整圈 |
| [DMA](../../tests/acceptance/validation/dma_model.json) | 所有权、通知、代数与 ARM 调用位置 | 835 序列，4399 步 × 21 字段一致 | UART TX 受限模型。硬件静止需另核对 |
| [RAM](../../tests/acceptance/validation/ram_model.json) | Rust 栈与前缀区间 | M4、M7 各 12674 步，接受 1410，拒绝 11264 | 区间覆盖及无越界前提。汇编另用 CPU 代理执行 |

Lean 证明针对定义和假设。对照执行是有限数据差分。静态 ABI 检查、CPU 代理和实板采样分别缩小与实现之间的差距。机器码端到端对应仍为 UNKNOWN。[计费](../TIME_PROTECTION.md) · [DMA](../DMA_MODEL.md) · [RAM](../RAM_RESTART.md) · [增量](../INCREMENTAL.md)

## 编辑器与开发流程

[编辑器记录](../../tests/acceptance/validation/editor.json)包含 29 条浏览器结果、WebView2 159.0.4402.72 原生自检中的 14 个动作、VS Code 1.136.1 的独立安装与 23 个命令注册检查。覆盖受限工作区、离线提示、草稿、蓝色深浅主题、中英文、配置、构建、核对与过期状态。没有在界面中执行烧录。

早先一次浏览器测试在 8 秒内未看到 TOML 页面，保留为 FAIL。后续 29 条均通过。未证明该超时永远不会重现。原生检查与扩展的当次摘要单列，重打包后的二进制应另做冒烟测试。

## 命令明细

秒数按进程起止 UTC 秒计算。0 表示不足记录精度。修订列是相应批次开始时的工作树提交，脚本和输出摘要见完整清单。Python 文件需由 Python 运行，Lake 在 proof 目录执行，详细环境和参数以检查脚本为准。

| 编号 | 类别 | 命令 | 最近结果 | 次数 | 秒 | 批次修订 |
| --- | --- | --- | --- | --- | --- | --- |
| <a id="h01"></a>H01 | Rust 工作区 | `cargo test --locked --offline --workspace --all-features -j 1` | PASS | 1 | 81 | `adae991756` |
| <a id="h02"></a>H02 | Rust 工作区 | `cargo clippy --locked --offline --workspace --all-targets --all-features -j 1 -- -D warnings` | PASS | 1 | 28 | `adae991756` |
| <a id="h03"></a>H03 | 移植源码和目标文件 | [`scripts/check-port-sources.py --rust --cross --json`](../../scripts/check-port-sources.py) | PASS | 2 | 19 | `c092d95c52` |
| <a id="h04"></a>H04 | 移植源码和目标文件 | [`tests/host/port_static.py --rust --cross`](../../tests/host/port_static.py) | PASS | 2 | 17 | `c092d95c52` |
| <a id="h05"></a>H05 | CPU 代理和汇编 | [`tests/host/port_contract.py --cross --qemu`](../../tests/host/port_contract.py) | PASS | 1 | 38 | `b73ef8ea3a` |
| <a id="h06"></a>H06 | CPU 代理和汇编 | [`tests/host/fill_blocks.py`](../../tests/host/fill_blocks.py) | PASS | 1 | 5 | `b73ef8ea3a` |
| <a id="h07"></a>H07 | 台架离线复核 | [`tests/host/bench.py`](../../tests/host/bench.py) | PASS | 4 | 8 | `444d3e8402` |
| <a id="h08"></a>H08 | 台架离线复核 | [`tests/host/bench_runs.py`](../../tests/host/bench_runs.py) | PASS | 3 | 7 | `bbe4cd3e1e` |
| <a id="h09"></a>H09 | 台架离线复核 | [`tests/host/swd_identity.py`](../../tests/host/swd_identity.py) | PASS | 3 | 1 | `bbe4cd3e1e` |
| <a id="h10"></a>H10 | 台架离线复核 | [`tests/host/publications.py`](../../tests/host/publications.py) | PASS | 3 | 0 | `bbe4cd3e1e` |
| <a id="h11"></a>H11 | 台架离线复核 | [`tests/host/checkpoint_replay.py`](../../tests/host/checkpoint_replay.py) | PASS | 4 | 3 | `444d3e8402` |
| <a id="h12"></a>H12 | 台架离线复核 | [`tests/host/firmware_identity.py`](../../tests/host/firmware_identity.py) | PASS | 3 | 3 | `bbe4cd3e1e` |
| <a id="h13"></a>H13 | 台架离线复核 | [`tests/host/quota_trace.py`](../../tests/host/quota_trace.py) | PASS | 3 | 1 | `bbe4cd3e1e` |
| <a id="h14"></a>H14 | 台架离线复核 | [`tests/host/interval_trace.py`](../../tests/host/interval_trace.py) | PASS | 3 | 2 | `bbe4cd3e1e` |
| <a id="h15"></a>H15 | 台架离线复核 | [`tests/host/lock_recovery.py`](../../tests/host/lock_recovery.py) | PASS | 3 | 0 | `bbe4cd3e1e` |
| <a id="h16"></a>H16 | 开发接口 | [`tests/host/cli_help.py`](../../tests/host/cli_help.py) | PASS | 1 | 3 | `b73ef8ea3a` |
| <a id="h17"></a>H17 | 开发接口 | [`tests/host/editor.py`](../../tests/host/editor.py) | PASS | 1 | 25 | `b73ef8ea3a` |
| <a id="h18"></a>H18 | 开发接口 | [`tests/host/service_policy.py`](../../tests/host/service_policy.py) | PASS | 1 | 1 | `b73ef8ea3a` |
| <a id="h19"></a>H19 | 开发接口 | [`tests/host/console_rx.py`](../../tests/host/console_rx.py) | PASS | 1 | 12 | `b73ef8ea3a` |
| <a id="h20"></a>H20 | 开发接口 | [`tests/host/record_ports.py`](../../tests/host/record_ports.py) | PASS | 1 | 1 | `b73ef8ea3a` |
| <a id="h21"></a>H21 | 开发接口 | [`tests/host/starters.py`](../../tests/host/starters.py) | PASS | 1 | 3 | `b73ef8ea3a` |
| <a id="h22"></a>H22 | 开发接口 | [`tests/host/rust_sdk.py`](../../tests/host/rust_sdk.py) | PASS | 1 | 4 | `b73ef8ea3a` |
| <a id="h23"></a>H23 | 开发接口 | [`tests/host/tutorial.py`](../../tests/host/tutorial.py) | PASS | 1 | 11 | `b73ef8ea3a` |
| <a id="h24"></a>H24 | 开发接口 | [`tests/host/port_schedule.py`](../../tests/host/port_schedule.py) | PASS | 1 | 11 | `b73ef8ea3a` |
| <a id="h25"></a>H25 | 设备权限和分步操作 | [`tests/host/stepped_stand.py`](../../tests/host/stepped_stand.py) | PASS | 1 | 1 | `c092d95c52` |
| <a id="h26"></a>H26 | 设备权限和分步操作 | [`tests/host/stepped_io.py`](../../tests/host/stepped_io.py) | PASS | 1 | 2 | `c092d95c52` |
| <a id="h27"></a>H27 | 设备权限和分步操作 | [`tests/host/adc_window.py`](../../tests/host/adc_window.py) | PASS | 1 | 1 | `c092d95c52` |
| <a id="h28"></a>H28 | 设备权限和分步操作 | [`tests/host/bench_profiles.py`](../../tests/host/bench_profiles.py) | PASS | 1 | 5 | `c092d95c52` |
| <a id="h29"></a>H29 | 设备权限和分步操作 | [`tests/host/tmp102.py --elf`](../../tests/host/tmp102.py) | PASS | 1 | 22 | `c092d95c52` |
| <a id="h30"></a>H30 | 设备权限和分步操作 | [`tests/host/budget_timer.py --elf`](../../tests/host/budget_timer.py) | PASS | 1 | 50 | `c092d95c52` |
| <a id="h31"></a>H31 | 独立映像和增量变更 | [`tests/host/scopes.py`](../../tests/host/scopes.py) | PASS | 1 | 72 | `c092d95c52` |
| <a id="h32"></a>H32 | 独立映像和增量变更 | [`tests/host/incremental.py`](../../tests/host/incremental.py) | PASS | 1 | 232 | `c092d95c52` |
| <a id="h33"></a>H33 | 独立映像和增量变更 | [`tests/host/loaded_control.py`](../../tests/host/loaded_control.py) | PASS | 1 | 35 | `c092d95c52` |
| <a id="h34"></a>H34 | 模型与实现 | `lake build` | PASS | 1 | 6 | `adae991756` |
| <a id="h35"></a>H35 | 模型与实现 | [`tests/acceptance/ram_model.py --json`](../../tests/acceptance/ram_model.py) | PASS | 1 | 6 | `adae991756` |
| <a id="h36"></a>H36 | 模型与实现 | [`tests/acceptance/calendar_model.py --json`](../../tests/acceptance/calendar_model.py) | PASS | 1 | 6 | `adae991756` |
| <a id="h37"></a>H37 | 模型与实现 | [`tests/acceptance/meter_model.py --json`](../../tests/acceptance/meter_model.py) | PASS | 1 | 6 | `adae991756` |
| <a id="h38"></a>H38 | 模型与实现 | [`tests/acceptance/dma_model.py --glue --json`](../../tests/acceptance/dma_model.py) | PASS | 1 | 7 | `adae991756` |
| <a id="h39"></a>H39 | 模板和示例 | [`tests/host/all_examples.py --stm32 --temporary --output target/acceptance/STM32.json`](../../tests/host/all_examples.py) | PASS | 1 | 1350 | `b73ef8ea3a` |
| <a id="h40"></a>H40 | 模板和示例 | [`tests/host/starters.py --build`](../../tests/host/starters.py) | PASS | 1 | 306 | `b73ef8ea3a` |
| <a id="h41"></a>H41 | 归档和历史 | [`scripts/check-review.py --records-only --assurance`](../../scripts/check-review.py) | PASS | 2 | 3 | `444d3e8402` |
| <a id="h42"></a>H42 | 归档和历史 | [`tests/acceptance/replay.py --json`](../../tests/acceptance/replay.py) | PASS | 2 | 2 | `444d3e8402` |
| <a id="h43"></a>H43 | 外设控制 | [`tests/host/adc.py --matrix`](../../tests/host/adc.py) | PASS | 1 | 165 | `22cb546db4` |
| <a id="h44"></a>H44 | 外设控制 | [`tests/host/packages.py --matrix`](../../tests/host/packages.py) | PASS | 1 | 33 | `22cb546db4` |
| <a id="h45"></a>H45 | 外设控制 | [`tests/host/device_grants.py --matrix`](../../tests/host/device_grants.py) | PASS | 1 | 199 | `22cb546db4` |
| <a id="h46"></a>H46 | 外设控制 | [`tests/host/timer_control.py --matrix`](../../tests/host/timer_control.py) | PASS | 1 | 146 | `22cb546db4` |
| <a id="h47"></a>H47 | 外设控制 | [`tests/host/sd_read.py`](../../tests/host/sd_read.py) | PASS | 1 | 32 | `22cb546db4` |
| <a id="h48"></a>H48 | 外设控制 | [`tests/host/guard_profiles.py`](../../tests/host/guard_profiles.py) | PASS | 1 | 60 | `22cb546db4` |
| <a id="h49"></a>H49 | 通信与服务 | [`tests/host/frames.py`](../../tests/host/frames.py) | PASS | 1 | 27 | `22cb546db4` |
| <a id="h50"></a>H50 | 通信与服务 | [`tests/host/ipc_matrix.py`](../../tests/host/ipc_matrix.py) | PASS | 1 | 172 | `22cb546db4` |
| <a id="h51"></a>H51 | 通信与服务 | [`tests/host/byte_ipc.py`](../../tests/host/byte_ipc.py) | PASS | 1 | 105 | `22cb546db4` |
| <a id="h52"></a>H52 | 通信与服务 | [`tests/host/block_ipc.py`](../../tests/host/block_ipc.py) | PASS | 1 | 198 | `22cb546db4` |
| <a id="h53"></a>H53 | 通信与服务 | [`tests/host/event_ipc.py`](../../tests/host/event_ipc.py) | PASS | 1 | 50 | `22cb546db4` |
| <a id="h54"></a>H54 | 通信与服务 | [`tests/host/service_matrix.py`](../../tests/host/service_matrix.py) | PASS | 1 | 19 | `22cb546db4` |
| <a id="h55"></a>H55 | 时限和配置 | [`tests/host/realtime.py`](../../tests/host/realtime.py) | PASS | 1 | 95 | `22cb546db4` |
| <a id="h56"></a>H56 | 时限和配置 | [`tests/host/latency.py`](../../tests/host/latency.py) | PASS | 1 | 87 | `22cb546db4` |
| <a id="h57"></a>H57 | 时限和配置 | [`tests/host/control.py`](../../tests/host/control.py) | PASS | 1 | 26 | `22cb546db4` |
| <a id="h58"></a>H58 | 时限和配置 | [`tests/host/ready_dynamic.py`](../../tests/host/ready_dynamic.py) | PASS | 1 | 30 | `22cb546db4` |
| <a id="h59"></a>H59 | 时限和配置 | [`tests/host/compact_profiles.py`](../../tests/host/compact_profiles.py) | PASS | 1 | 97 | `22cb546db4` |
| <a id="h60"></a>H60 | 时限和配置 | [`tests/host/job_sampling.py --matrix`](../../tests/host/job_sampling.py) | PASS | 2 | 149 | `444d3e8402` |
| <a id="h61"></a>H61 | 轨迹与异常 | [`tests/host/observer.py --matrix`](../../tests/host/observer.py) | PASS | 1 | 231 | `22cb546db4` |
| <a id="h62"></a>H62 | 轨迹与异常 | [`tests/host/partition_trace.py --check`](../../tests/host/partition_trace.py) | PASS | 1 | 3 | `22cb546db4` |
| <a id="h63"></a>H63 | 轨迹与异常 | [`tests/host/partition_trace.py --matrix`](../../tests/host/partition_trace.py) | PASS | 1 | 295 | `22cb546db4` |
| <a id="h64"></a>H64 | 轨迹与异常 | [`tests/host/self_test.py`](../../tests/host/self_test.py) | PASS | 1 | 33 | `22cb546db4` |
