# 重放 SSRTOS 保证证据

[差距与已知限制](../../docs/ASSURANCE_GAP.md) · [风险、实现与模型](../../docs/ASSURANCE_CASE.md) · [使用手册](../../docs/SAFETY_MANUAL.md) · [长期计划](../../docs/LONG_VERIFICATION.md)

## 离线查阅

将仓库或源码归档完整解压后，在本地打开[差距筛选页](../../docs/ASSURANCE_GAP.html)。可按状态、主题、风险编号或多个关键词查找，点击条目编号可定位。网页由 Markdown 报告和风险映射生成，断网即可使用。在 GitHub 上浏览时可直接阅读 Markdown 版。两个版本按项核对，分项计数不代表认证进度。

```powershell
python tests/assurance/view.py --check
# 已配置项目 UI 测试依赖时，可用无头 Edge 检查本地链接、筛选、窄屏和深色布局
. .\scripts\ui-tools.ps1
node tests/assurance/view.cjs
```

更新检查项后先审阅报告和风险映射，再运行 `python tests/assurance/view.py` 更新静态页面。重建索引时也会重算页面，防止过时的结论进入快照。

## 只检查公开材料

从仓库根目录执行。需要 Python 3.11 或更高版本，保留源码原始字节和 LF 换行，不能启用 `python -O`。第一条只用标准库，支持不含 .git 的源码归档。第二条另需完整 Git 历史。

```powershell
python tests/assurance/check.py
python tests/assurance/check.py --history
```

已有模板验收流程也支持 `python scripts/check-review.py --records-only --assurance`，一并检查模板、统计页面和保证账本。默认检查不更改已提交的结果，不编译，不连接开发板。按本版 `tools/cli/src/inputs.rs` 的范围分别重算固件和仿真 SDK 输入，核对工程、平台、应用、二进制、板上记录和责任边界。按 49 个编号检查六类风险与引用的双向关系。`--history` 还从固定 Git 修订提取 SDK 对比，检查基线祖先关系。来源未受信时，应先独立验证仓库和修订身份。

`results/index.json` 绑定已审查的输入、报告与结果。它不自我散列，也不包含不断追加的 `docs/STATUS.md`。用包含索引的 Git 提交标识整套材料。只有更新证据及对应规则、确认差异后才显式运行 `python tests/assurance/check.py --write --history`。普通验收不加 `--write`。摘要一致性、数值检查与签署意见分别保管。

## 重新计算

本轮在 Windows x64、PowerShell 7、CPython 3.14 环境完成。默认工具位置为 `D:\Tools\Environment`，可通过 `SS_TOOLS` 指向本机工具根。配置参见 [Windows 说明](../../docs/WINDOWS.md)、[工具链策略](../../tools/profiles/protected-v1.toml)和[依赖清单](../../docs/DEPENDENCIES.md)。需预装 Rust 1.90.0 及对应裸机目标、GNU Arm 14.3.Rel1、Lean 4.19.0、QEMU、LLVM 23.1.8 和锁定依赖。以下主机命令使用源码树下的新 CLI。请勿混入旧 `dist` 内的工具或外加 CFLAGS、RUSTFLAGS、RUSTUP_TOOLCHAIN 和 Cargo 参数覆盖。

```powershell
. .\scripts\env.ps1
$env:Path = "$env:SSRTOS_SDK\target\debug;$env:Path"
$env:PYTHONPATH = Join-Path $ToolRoot 'SSRTOS-Assurance\python'
$env:CARGO_NET_OFFLINE = 'true'
python tests/assurance/host.py --check
python tests/assurance/proofs.py --check
python tests/assurance/lifecycle.py --check
python tests/assurance/incremental.py --check
python tests/assurance/contracts.py --check
python tests/assurance/timing.py --check
python tests/assurance/layers.py --check
python tests/assurance/campaign.py --check
```

`host.py` 运行 fmt、clippy、构建、全功能 Rust 主机测试和归档重放。`proofs.py` 在 proof 下构建根模块，逐条查询公理。`lifecycle.py` 另在 `target/assurance/lifecycle.tsv` 留下本地对照表。`incremental.py` 独立运行 10 条增量命题、48 组需求对照与两项配置变更。`contracts.py` 直接执行权限对照。`timing.py` 从不同程序分开统计。`campaign.py` 只校验模板和负对照。

源码复杂度检查额外依赖 [Tree-sitter](requirements.txt)。只在缺少依赖时安装，放到仓库外。下面的安装命令按 Windows x64 CPython 3.14 的固定摘要核对安装包。其他平台需单独确认对应 wheel 及许可，不应冒充此工具基线。

```powershell
python -m pip install --target $env:PYTHONPATH --only-binary=:all: --require-hashes -r tests/assurance/requirements-win.lock
python tests/assurance/review.py --check
python tests/assurance/c_coverage.py --check
python scripts/dependencies.py --check
```

LLVM 在其他位置时给 `c_coverage.py` 添加 `--llvm-bin`。保留每份编译的配置和统计，不能把不同路由或测试程序相加。依赖复核还需要原 Cargo 缓存、Node 和 WebView2 物料及 ESP Python 安装元数据，`scripts/dependencies.py --esp-site` 可指定后者。不具备本地工具时先只检查公开材料。

[恢复条件教学示例](RecoveryExample.lean)单独运行，不计入正式工程定理数。在 `proof` 目录中先运行 `lake build SSAssurance`，再运行 `lake env lean -DwarningAsError=true ../tests/assurance/RecoveryExample.lean`。核对三个 `#print axioms` 均仅使用 `propext`，不从此示例推导硬件行为。

## 按改动选择增量复验

- 用 `python tests/assurance/layers.py --compare 上次的layers.json` 得到失效项和可人工审查项。失效分析覆盖列出的静态来源，外部环境变化由集成方主动扩展。**未失效不等于获准复用**。
- 配置和应用影响分析用 `python tests/host/incremental.py`。包注册权限及混合 C/Rust 镜像用 `python tests/host/packages.py --matrix`。需要 QEMU 和构建工具，不访问探针。
- 调度器或异常代码变化后，执行 `python tests/performance/ready_report.py --check`。先把新架构轨迹输出到 `python tests/architecture/run.py --output target/assurance/architecture-traces.json` 指定的文件，人工比较，确认后才更新公开记录并以 `python tests/performance/trace_report.py --check` 验证。
- 证明模型或时间参数变化后，`python tests/performance/realtime_report.py --check` 会重新生成并复核三块 MCU 的条件证书。历史实测不能自动跟随模型更新。
- 受影响示例可用 `python tests/host/all_examples.py driver shell dynamic rust_dynamic ipc telemetry --output target/assurance/examples.json` 重建。对照[本轮子集](results/examples.json)，保留既往全量记录对应的版本条件。用 `python tests/performance/example_report.py --check --current-local` 核对 12 个新镜像，`--local` 还要求保留历史镜像。

前两条命令二选一。第一条重建四组实例并复验，第二条只复验已有产物。`--check` 对比当前提交的摘要，遇到路径、工具链或源差异会失败。此时保留原记录，在独立工作树中解释并复核差异。没有相同 ELF 就不能继承实板结论。已具有相应产物时，从第二条开始。

```powershell
python tests/assurance/targets.py --build --jobs 3 --check
python tests/assurance/targets.py --jobs 3 --check
python tests/assurance/admission.py --check
python tests/assurance/binary.py --check
python tests/assurance/privileged.py --check
```

目标输出在 `target/assurance/targets`。`admission.py --project 工程目录` 复核已有 Protected 开发工程的配置和制品并输出审查资料。`binary.py` 只接受三份已绑定的生命周期目标固件，使用 GNU Arm nm/objdump。`privileged.py` 只检查这三份实板 ELF 的代码标签、编译配置和直接引用。公开的 [CSV](results/privileged.csv) 地址均为十六进制，`address` 至 `limit` 为左闭右开区间。`calls`、`jumps` 和 `falls` 分别记录直接调用、跨标签分支、两处汇编顺序衔接。`nonforward` 列出本标签内回跳或自跳。`computed` 和 `events` 分别列出待解的间接转移和屏蔽、等待等事件。各项格式为地址、冒号和目标或类型。离线总检查会重算引用关系，但只有重建和反汇编才会重新提取指令位置。`delta.py --check` 另需历史 Git 对象和本机 `target/bench/artifacts` 两批原始归档，公开 JSON 无法重建未随仓库分发的旧 ELF。这里没有探针写入命令。新增实测须按[授权台架流程](../hardware/README.md)执行。

## 本机实测镜像复核包

[36 项文件摘要](results/specimens.json)按实板 ELF、应用 ELF 和 BIN、编译命令、平台工具、配置、生成的 Lean 输入和报告定位三份实测固件。公开源码归档仅含摘要和记录，不含原始镜像。持有镜像的复核者可在仓库根目录检查。打包命令只在 Git 工作树干净、历史和账本一致时使用。

```powershell
python tests/assurance/specimens.py --check
python tests/assurance/specimens.py --pack
```

第二条命令生成 `target/assurance/SSRTOS-local-review-<修订>.zip` 和同名 SHA-256 校验文件。**只供本机或经授权的内部复核。** 包括原始工具路径和可执行固件，使用前另核许可和保密范围，勿上传到 GitHub。解压到空目录，进入解压后的项目根目录。不要覆盖原工作树。先运行以下前两条标准库检查。具备本版 GNU Arm 工具时再做后两项反汇编复查。

```powershell
python tests/assurance/check.py
python tests/assurance/specimens.py --check
python tests/assurance/binary.py --check
python tests/assurance/privileged.py --check
```

`specimens.py` 直接核对镜像身份、应用分区和装载字节，并对互换应用 ELF、截短固件和改写地址做拒绝对照。归档有选择地保留 36 个文件，不包括完整构建目录、CLI、Git 历史或先前版本的所有产物。不能代替 `admission.py` 的工程复验、Lean 重跑或台架复测。摘要不证明提供者身份。本包不用于部署。

## 判定失败时

停止对相应材料赋予信用。保留首个失败命令、工具版本、输入、原镜像与差异。区分计量环境不一致、实现回归、旧结果过期和脚本错误。修复后用失败用例和相邻边界复验，更新[问题清单](../../docs/KNOWN_ISSUES.md)与复核意见。`--check` 之外的生成脚本通常会写入结果文件，不能以重写基线代替调查。
