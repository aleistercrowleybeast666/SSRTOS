# SSRTOS 验收

[当前判据与历史映射](../../docs/acceptance/MATRIX.md)只给登记过适用输入和记录的配置记分。用 `python tests/acceptance/scope.py --check` 核对五类表格、原始矩阵、冻结清单和记录摘要。去掉 `--check` 可重新生成。没有输入匹配时保留 UNKNOWN，检查表格一致并不代表所有功能通过。

- 用 `python tests/acceptance/relocate.py --pair path1 path2` 对当前 SDK 的两个独立目标构建重新执行制品核对。只替换已知根目录，保留参数和链接顺序，比较 ELF、HEX、BIN。原始命令摘要继续留在各自工程内。
- 在完整 Git 仓库运行 `python tests/acceptance/history.py --previous`，从 7505178 取原始源码和检查器到临时目录。旧结果只适用于对应制品。下文涉及 R1 固定输入的检查必须在该提交运行。新版本不能把旧摘要改成自己的输入。

## 机制与研究分开记录

普通功能与保护验收只针对明确声明的能力、版本和硬件。承诺时限或服务供应时要给出可检查的条件及验证，缺证保持 UNKNOWN。C02、C04、C07、D04 在[研究附录](../../docs/acceptance/MATRIX.md#research)单列，均从五类总数中排除。保留已有模型和 Protected 配置检查。C01 是受测条件下的观测值。

### 按声明核对

`python tests/acceptance/scope.py --check --negative` 复核矩阵与决策逻辑，包括缺证、失败和范围选错时的处理。合成的反例不登记为硬件证据。

```text
python tests/acceptance/scope.py --assess Standard --include A08 A22a D01
python tests/acceptance/scope.py --assess Protected --include A24 A53 B11 D12
python tests/acceptance/scope.py --assess Protected --include B49
python tests/acceptance/dma_cache.py --negative
python tests/acceptance/controller_case.py --negative
python tests/acceptance/retirement.py
python tests/acceptance/scope.py --assess Protected --include A20 A26 A27 B49
python tests/alpha/endpoint_scope.py
python tests/acceptance/scope.py --assess Standard --include A28 A30
python tests/acceptance/scope.py --assess Standard --include A22c
python tests/acceptance/scope.py --assess Protected --include A30
python tests/acceptance/scope.py --assess Protected --include C12
```

结果为 JSON。`--assess` 单独使用时仅检查所选能力和共同参考范围。`evidence_issues` 指出未通过的记录编号。缺文件、输入失配、漏登记会阻止相应条目通过。`--check` 另行核对完整归档与表格，包括研究附录，二者可以联合使用。跨板示例 A52 的本轮镜像限 Protected，F103C8 的 A47 及指令缓存 C08 和短测 C13 样本限 Standard。

[H743 开启 D-cache 的 Protected DMA 故障恢复](../../docs/acceptance/DEVICE_RECOVERY.md)包含离线回放与可选实板复验。B49 不覆盖接收或其他通道。B13e、B13g 限于独占的内部比较器与静默回环。B13f 复核同步 GPIO 权限以及停止和换代时不隐式写引脚。`retirement.py` 需要 Rust 工具链，离线编译主机替身。实物对端需单独选择。A22c 的组合读写仍缺证，A28 的双端通信与 A30 的单线读卡见[分项复审](../alpha/FIELD30.md#原验收项的复审)。内部回环不能代替真实帧交换，单一对端不能外推到其他总线。电平、波形、精度和外部负载安全由整机项目负责。

退出码 0 表示所选参考证据 PASS，1 表示未通过或资料核对出错，2 表示参数无效。带 `--assess` 不重写表格。参考功能由[矩阵](../../docs/acceptance/MATRIX.md)列出，附加项只可增加要求。按设备追加对应的所有权与恢复条件，例如 Protected 的 A24 追加 B10、B11 和 B13a。选择 Protected A29 或 A30 会纳入 B13h、B48 和 A53。[原生存储](../../docs/STORAGE.md)按静态所有者与范围有条件开放。鉴于在途写入的证据缺口，B13h 仍为 UNKNOWN。旧版拒绝策略只对原修订有效。原始 F44 和研究扩展不作为声明参数。

核对范围限于表内参考记录。维护者须列出拟支持的附加能力和已承诺的具体性能。集成者还需比对构建制品、目标配置和工作负载。该命令无法从产品需求自动推断时限，也不授予发布或部署资格。选择 C12 而实际硬件假设缺证时预期为 UNKNOWN。

用 `python tests/acceptance/physical.py` 离线重放 [M4 记录](validation/clock-m4.json)。检查两次时钟快照、编译输入、Flash 范围、通信进展和 2,048 段调度的分账。重做实验见 [STM32 平台与时钟](../../docs/STM32_PLATFORM.md)。这里的重放不接触实物。

### 准备独立的参考工程

用[参考工程入口](../../docs/WINDOWS.md#准备参考工程)批量复做三板示例。`--sources-only` 仅校验配置，输出的 `PROJECTS.json` 不含制品摘要。默认运行的 `artifact` 与 `reference` 均须为 PASS 才能把本地制品关联到原有台架配置。`hardware_run` 始终为 false。`roots_changed` 只允许改变 SDK 和工程根目录。可以在 SDK 根目录单独复核已有的 F407 示例。

```powershell
python tests/acceptance/board_delta.py --project f407ve-display_demo 'D:\Projects\ThreeBoards\STM32F407VET6\display_demo'
```

将同一路径改配 `h743zi-storage_demo` 应返回非零。用原输出目录再次准备工程、重复指定同一工况或选择不支持的组合也应被拒绝，已有文件不得改变。

### 双向追踪和复用

[工程报告](../../docs/acceptance/ENGINEERING.md)汇总平台限制、实测条件、覆盖、缺陷及复用决策。[追踪表](../../docs/acceptance/TRACEABILITY.md)按需求、源码、试验、记录和镜像建立关联。在本地浏览器中打开[离线验收页](../../docs/acceptance/CURRENT.html)，可从 11 个示例范围复制复验命令。页面显示生成时的快照，搜索或筛选只改变可见条目。改动工程后，应在仓库或解压的 SDK 根目录重新执行复制的命令并检查输出。下列命令均在本地处理已有记录。

```powershell
python tests/acceptance/engineering.py --check
python tests/acceptance/engineering.py --find B13a
python tests/acceptance/engineering.py --find platform/stm32/src/dma.rs
python tests/acceptance/engineering.py --find g474rc-quota-pll
python tests/acceptance/engineering.py --find H39
python tests/acceptance/cache_pair.py
python tests/acceptance/accounts.py --check
```

最后一条仅重建本轮 15 组计费轨迹的证明输入。可选 `--prove` 替代 `--check`，用已有 Lean 4.19.0 模型复验保存的片段。核对的对象限于已观测到的计数、所有权投影和补充周期，不推导新执行的时间保证。`engineering.py --write` 在更新矩阵后再生追踪表和离线验收页。`--find` 支持 H、N 用例编号和完整 ELF 摘要，`evidence` 是直接判据，其他关联项提示变更影响范围。

`cache_pair.py` 默认复核 H743 的开关指令缓存记录和反例。实板复做必须先确保供电、探针与 H743 目标、载入范围和镜像已被授权并核对。`--witness PROJECT LOG PROBE ELF --output 新文件` 使用同次编程及采样的 `flash.json`、`observation.json` 和完整 ELF 摘要，**短暂停核并恢复**，不执行写 Flash。两次各自独立采集后用 `--pair OFF ON --output 新文件` 合并。不得将缓存开关实测推广到 D-cache 或其他时钟。

`engineering.py --check` 还会重读 [F407 ADC 诊断样本](validation/adc-readback.json)。各样本 `tag` 按 `points` 记录调试状态、初始栈地址、CPUID、DBGMCU_CR、CFSR、RCC_AHB1LPENR、报告头及版本。`fields` 是提交字、23 字报告、再次读取的提交字。使用 `swd.stable_publications` 拒绝整组内任意错误，再用 `adc_window.snapshots` 和 `progress` 核对完整观察点。诊断中的单份可解码计数不参与验收。台架条件和复现顺序见[补测记录](../../docs/acceptance/ENGINEERING.md)。

## 本轮台架与时序

[跨板时序对照](../../docs/acceptance/MEASUREMENTS.md)使用 16 组本轮实测、3 组上版同台重测和 2 组同制品复用。下面的核对不访问探针。

```powershell
python tests/acceptance/measured.py --check --negative
python tests/acceptance/physical.py --file tests/acceptance/validation/clock-m7.json
python tests/acceptance/physical.py --regression --file tests/acceptance/validation/adc-f407.json
python tests/acceptance/demos_live.py
python tests/acceptance/demos_live.py --case display_demo
python tests/acceptance/demos_live.py --case storage_demo
python tests/acceptance/demos_live.py --case scratch
```

`measured.py --write` 从保存的样本重新生成页面。仅有上版本地便携包及两组对应 BIN 的台架能另加 `--compare-binaries`，核查传入的每个制品摘要与变化位置。`--collect` 读取 target 中既有日志，不能覆盖已有记录。不要把 QEMU 主机运行时间计入目标时序。见[AN500 主机超时复验](validation/simulation-incidents.json)。

## 当前制品和应用核对

[三板明细](../../docs/acceptance/BOARD_CHANGES.md)记录 137 个配置。另有 H743 两份缓存配置和三份片内控制器恢复配置。`revision.py` 以[受测 SDK 变更](validation/device-revision.json)和[差异记录](validation/device-builds.json)还原全部 139 个原工况的精确输入，对[14 个变更镜像](validation/device-reruns.json)要求新记录。下列命令仅核对已归档数据及关联输入。使用当前工程的 Python 3.11 或更高版本，从源树根目录运行。历史数据的核对方法见后文。

```powershell
python tests/acceptance/revision.py --check --negative
python tests/acceptance/board_delta.py --check --negative
python tests/acceptance/protection_runs.py --check --negative
python tests/acceptance/demos_live.py --case media
python tests/acceptance/host_evidence.py --current
python tests/acceptance/application_suite.py --current --check
python tests/acceptance/protected_elf.py --current --check
python tests/acceptance/source_inventory.py
```

有保留原工程的台架可加做以下两步。第一步调用真实制品核对，检查指定工程的构建与记录是否相同。第二步使用原始 55 个 Protected 目录和匹配的 GNU Arm 工具重读 ELF、BIN 与命令，逐条检查选定汇编路径、向量、特权指令位置和应用链接，复验 315 个反例。两步均不操作探针，均不能证明全指令语义或执行时间。只带记录的 SDK 不含这批临时目录。

```powershell
python tests/acceptance/board_delta.py --check --project f407ve-quota target/recovery/renew/f407ve-quota
python tests/acceptance/protected_elf.py --current --original target/recovery/renew --controllers target/recovery/fixed
```

如保留重建目录、原项目和本地观察记录，可用 `python tests/acceptance/revision.py --check --collect target/recovery/renew --live target/live` 从现有文件重算差异，无探针操作。`python tests/acceptance/accounts.py --check` 重算 15 组有限轨迹投影。`--prove --reuse` 复用 11 组相同证明，运行 4 组变化轨迹和反例。`--prove` 全部重跑。原始病例、无效读数和证明按其镜像保留，不能把有限样本推广为 WCET。

用 [应用复验脚本](application_suite.py) 的 `--output <新文件>` 可本机重新链接四个工程，并执行 QEMU 请求、镜像与记录布局检查。外设演示与小范围擦写有单独的[硬件操作说明](../hardware/README.md)。不要以复核记录为理由执行擦写。

## 历史 R1 复核

在仓库根目录运行。以下命令不使用探针，不修改板卡。离线重放证明归档内部一致，无法替代在指定硬件上的新实验。

|命令|核对内容|
|---|---|
|`python tests/acceptance/replay.py --json`|程序和配置摘要、CPU 与芯片、目标范围、读回、受测状态、进展、预期故障、失败现场、回绕、模型与静态结果的保留范围|
|`python tests/host/checkpoint_replay.py`|52 个现场、元数据、计费及恢复反例，另有 4 个 JSON 与索引反例|
|`python scripts/check-review.py --records-only --assurance`|当前归档、原示例和 A26 的 185 个历史结果文件，不要求访问 Git 历史|
|`python scripts/check-review.py --records-only --history`|以上内容及从本地完整 Git 历史解出 6c06dda，在其原环境约束下用原脚本复核 295 项文件和 49 条要求|
|`python tests/acceptance/meter_model.py --json`|实际运行 Lean 与 Rust 计费差分|
|`python tests/acceptance/calendar_model.py --json`|延迟节拍、跨圈、逐步推进、空闲缝隙、双作业期限和释放事件的 Lean 与 Rust 对照|
|`python tests/acceptance/dma_model.py --glue --json`|实际运行 DMA 模型、Rust 和 ARM 连接点检查。源码语法检查使用与移植静态套件相同的 Python 依赖|

## 记录和结论

- [checkpoints](checkpoints) 中的每组试验都保留原始结果。R1-B2、R1-B3、R1-C0 分别对应 c14c661、bb0ae08、b7baf38。其余记录按单项或整组标注提交。B5diag 有单独的诊断补丁。配置相同但 ELF 不同的运行不能折算为连续运行。
- [ledger.json](ledger.json) 存各文件按规范 JSON 序列化得到的 SHA-256。新文件经检查后才用 `python tests/acceptance/replay.py --extend` 加入。此命令拒绝覆盖或删除已登记文件。摘要用于身份核对，不具备数字签名的真实性保证。
- 重放返回 PASS 意味着留存的判据、结果和索引一致。输出的 recorded 独立统计曾经发生的 PASS 和 FAIL。没有中断证据的观察段不能联成长期运行。时间峰值属于样本。处理器速度、温度、电源变化和外部链路还需要相应设备与验证计划。
- 公开记录删除了探针号和主机路径。目标板正常镜像校验还会使用实际 ELF、段内容、应用符号和完整构建清单。重新链接或变更系统后须运行相应的构建、制品核对及受影响的硬件用例。
- 本目录的离线复核和历史重放均不改变正式构建。原 A26 检查器主动拒绝与 5029f77 输入不一致的 SDK，在当前源码上直接运行旧检查器会得到版本不匹配。不要为新源码改写历史索引。

## 历史 R1 镜像和换目录重建

[构建基线](validation/firmware.json)覆盖三块 P0 各 15 个 Protected 工况及 59 个 Standard 工况。未执行长时试验。`board-case` 标识配置，完整 ELF 摘要与配置、模式、工具链、用量、缓存及计费声明用于核查同一工况的适用性。同一 ELF 与配置的有效失败优先于通过。来源摘要也一致的记录标为同输入，只有制品一致的旧运行单列。报告不把旧运行计为新烧录。

```powershell
# 核对当前 SDK 文件、重新生成的输入与实板归档，不编译
python tests/acceptance/baseline.py
# 核对八项换根记录的内部一致性，不重新运行
python tests/acceptance/relocate.py --replay tests/acceptance/validation/rebuild.json
python tests/host/build_routes.py
# 使用一个新目录重新生成、编译、独立核对制品并比较
python tests/acceptance/relocate.py --build target/rebuild-a --case f407ve-lifecycle --case g474rc-records --case h743zi-dma_recovery
```

原始 `commands.json` 记录绝对目录。首次在不同路径运行 `baseline.py --build`，八项均已构建并通过独立制品核对，随后逐行严格比较在 `f407ve-compact` 首次报 `rebuild mismatch`。严格检查保留。若要复查同一地址的原始结果，可用 `baseline.py --existing <原工程父目录> --case <板型-工况>`。该命令要求每个原始字段完全一致。

[路径对照](validation/commands.json)从 104 份原始命令表建立，保留原始文件摘要、完整基线行的摘要、参数向量的换根摘要和计数。`relocate.py` 要求原始证据记录与实际 ELF、命令字节、输入清单一致。在独立核对新 ELF 后，仅将绝对路径起始处的 SDK 和工程根标记为不同角色。保留源文件后缀、路径分隔符、`-I`、两种路径映射的目标、参数顺序、选项和重复次数。字典里所有其他字段都必须与基线一致。换根复核不得覆盖原始记录，不能用于绕过 `ss verify` 或放宽增量复用。

[八项结果](validation/rebuild.json)为两块 M4 的 compact、latency，H743 的 services，以及三个示范命令中的 Protected 工况。只重建，不接探针。原始严格摘要仍然不同。对照表沿用建立时审核的原始输入，离线一致性检查不能单独证明原始数据来源或替代重编。

## 复查 R1 报告

先看[两张矩阵与板卡索引](../../docs/acceptance/README.md)。下列命令均从仓库或解压 SDK 的根目录运行，不接探针。使用 Python 3.11 或更新版本，保留断言。源码语法树检查的依赖见[移植检查](../../docs/PORT_STATIC.md)。

```powershell
python tests/acceptance/host_evidence.py
python tests/acceptance/application_suite.py --check
python tests/acceptance/source_inventory.py
python tests/acceptance/config_complexity.py --check
python tests/acceptance/trace_certificates.py --check
python tests/acceptance/protected_elf.py --check
python tests/acceptance/irq_prefix.py --check
python tests/host/prefix_paths.py
python tests/acceptance/pipeline_bench.py --check
python tests/host/pipeline_checks.py
python tests/acceptance/minimal_bench.py --check
python tests/host/minimal_checks.py
python tests/acceptance/report.py --check
python tests/host/report_checks.py
```

- `host_evidence.py` 核对归档与命令身份，按开始时间取同一条命令的最后一次尝试，保留所有失败记录。`application_suite.py --check` 核对混合应用结果与指定构建表，`source_inventory.py` 重新生成语法树统计并比对。
- `config_complexity.py --check` 核对[高复杂度函数与已测构建](../../docs/acceptance/COMPLEXITY.md)。`--projections` 按原配置重新解析语法树。使用 `python tests/host/config_screen.py` 检查条件组合和输入反例。
- `trace_certificates.py --check` 只按[轨迹](validation/trace_certificates.json)重建输入。去掉 `--check` 才会调用 Lean 编译模型、逐账户核对字面值并复核定理依赖。使用基线工具链，指定 `--work` 时须选择一个不存在的输出目录。
- `protected_elf.py --check` 核对[目标指令记录](../../docs/acceptance/OBJECTS.md)与板测身份。`irq_prefix.py --check` 比对[异常入口到计数器读数](../../docs/acceptance/IRQ.md)的指令图与费用关系。加 `--prove` 运行 Lean 证明。`prefix_paths.py` 在压缩图上逐条枚举完整路径。这些命令均不读实板，重新反汇编需要保有或重建对应 ELF。
- `pipeline_bench.py --check` 重新计算[三板工程包短测](../../docs/acceptance/PIPELINE.md)的每个采样值，另用 `pipeline_checks.py` 复核样本、设备、制品和实际运行条件的错误输入。三板补充检查独立于 104 个基线工况。
- `minimal_bench.py --check` 对照固定输入和原有数据流记录，核对两组 Standard 心跳与重新写回 Protected 后的帧计数。`minimal_checks.py` 检查采集、板型、恢复、时序、上下限与执行请求反例。见[三板报告](../../docs/acceptance/MINIMAL.md)。
- `report.py --check` 从归档读取证据、复算矩阵和板卡归属，逐字节核对生成的文件。去掉 `--check` 将更新生成的报告，无法替代实测。生成报告不应改变原始证据。

- `report_checks.py` 对四种状态组合、同一命令的重试、不同板型和工况、旧失败保留和输入字段变化做对照测试。还会核对手写摘要、生成结果和文档中的本地引用。遇到新的失败或缺证时，须保留该结果并一起更新摘要和回归样例。

[离线筛选页](../../docs/acceptance/index.html)也由 `report.py` 同时生成。安装与 SSStudio 测试相同的 Edge 和 playwright-core，设置 `NODE_PATH` 指向模块目录，运行 `node tests/host/acceptance.cjs`。测试在断网浏览器上下文中执行，验证两张表、板型和精确工况筛选、主题、内部证据链接及八种页面宽度。可选 `--preview` 把预览图放在 `target/acceptance`。

## 选择复测范围

```powershell
python scripts/check-cortex-m.py --list
python scripts/check-cortex-m.py ports --output target/acceptance/ports-new
python scripts/check-runtime.py peripherals ipc deadlines traces --list
python scripts/check-runtime.py ipc --output target/acceptance/ipc-new
python scripts/recheck.py target/acceptance/ipc-new --output target/acceptance/ipc-recheck --list
python tests/acceptance/ram_model.py --json
```

`ports` 只进行移植静态检查、类型和链接复核。模型、仿真和硬件另选。`recheck.py` 默认挑选未通过项，`--command` 可指定完整命令，去掉 `--list` 才会复测。新运行使用新目录，保留原始输出。汇集完整主机检查时，给 `host_evidence.py` 指定 `--collect` 后的各轮结果目录、`--examples` 对应的 STM32 表、`--starter-log` 启动示例输出和 `--directory` 新归档目录。不要把新版本的结果直接覆盖到[现有记录](validation)上。

实际接板前读[台架约束](../../docs/BENCH_RUNS.md)。确认芯片、探针、板级连接、运行模式和最终镜像。异常复位、失联或电源中断后重新开始，按试验段分别保留记录。

## 主机覆盖与条件证明环境

[C 与 Rust 覆盖报告](../../docs/acceptance/COVERAGE.md)把源码位置、原始方向、MC/DC 和未覆盖项分开。复核归档只用 `--check`。执行最新公共接口和队列边界测试可直接用 `python tests/acceptance/coverage_kernel.py --stable`，无需插件、额外运行库或硬件。

重新采集 Rust 条件方向需要独立的 Windows GNU x64 主机环境。该环境从未用于编译实板固件。LLVM 的计数器格式必须匹配编译器。主机 C 插桩使用 LLVM 23，Rust nightly 插桩使用它自带的 LLVM 21 工具。

1. 保持项目固定版 Rust 1.90.0。另用 `rustup toolchain install nightly-2025-11-18-x86_64-pc-windows-gnu --profile minimal --component llvm-tools`。已安装该 nightly 时用 `rustup component add llvm-tools --toolchain nightly-2025-11-18-x86_64-pc-windows-gnu`。
2. 通过 `--clang-bin` 指向 LLVM MinGW 23.1.8 的 bin，保证 PATH 有 UCRT64 GCC 16.1.0。只用 clang 链接，计数处理程序与编译器使用同一套 Rust 工具链。安装 SDK 本身不需要为此调整 PATH。
3. Windows GNU 的本机 nightly 没有内置 profiler_builtins。此次从 [MSYS2 compiler-rt 21.1.5](https://repo.msys2.org/mingw/ucrt64/mingw-w64-ucrt-x86_64-compiler-rt-21.1.5-1-any.pkg.tar.zst) 提取 `ucrt64/lib/clang/21/lib/windows/libclang_rt.profile-x86_64.a` 与随附 LICENSE。用本机 MSYS2 包信任库核过[签名](https://repo.msys2.org/mingw/ucrt64/mingw-w64-ucrt-x86_64-compiler-rt-21.1.5-1-any.pkg.tar.zst.sig)。包 SHA-256 为 `05875f714ce60871da72ccc0f54d8ab2e47f59384426a8fe9cae70f9344b8fe4`。用 `--profile-dir` 指向提取出来的库所在目录。脚本还独立检查该文件的摘要。SDK 不分发此主机运行库。
4. 运行 `python tests/acceptance/coverage_kernel.py`。用 `--work` 指定一个新目录可以保留计数原始文件及 LLVM 导出。默认只用临时目录。版本、输出摘要和每个方向均需匹配。另用 `python tests/acceptance/condition_guards.py` 真实执行相应的 Lean 模型。

第一次校准时发现编译器与 LLVM 23 原始记录格式不匹配，随后发现主机链接器丢弃了计数映射。两次都未作为测试结果。使用同版本的编译器运行库、处理工具和独立的主机链接选项后，实际校准得到预期的 3/4。固件仍由原配置控制。
