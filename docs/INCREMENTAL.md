# 应用变更、全局复查与证据复用

`ss impact` 用于安排复查工作。`ss verify` 独立核验当前制品。两个命令都可以在没有上版制品时使用。缺失上版时，工具把所有当前应用列入复查，清空已复用的记录。Protected 保留完整重建、资源和权限检查、工具链审计、Lean 检查和最终映像解码。

## 用三个应用复现一次变更

仓库中的[增量示例](../examples/incremental/README.md)包含三个独立 MPU 分区。source 用 C 写入 State，filter 用 Rust 读取，clock 使用独立窗口。以下命令只操作临时副本，在已配置的 SDK 环境中执行。

```powershell
. .\scripts\env.ps1
cargo build --locked --offline -p ss-cli -p ss-verify
$ss = (Resolve-Path .\target\debug\ss.exe).Path
$demo = Join-Path $env:TEMP ("ss-change-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $demo | Out-Null
Get-ChildItem -LiteralPath .\examples\incremental -File | Copy-Item -Destination $demo
& $ss build $demo
$header = Join-Path $demo 'tuning.h'
[IO.File]::WriteAllText($header, [IO.File]::ReadAllText($header).Replace('STEP 3u','STEP 7u'))
$estimate = & $ss impact $demo --json | ConvertFrom-Json
$estimate.data | Select-Object kind,direct,interface_affected,resource_time_affected
& $ss build $demo
$result = & $ss verify $demo --json | ConvertFrom-Json
$result.data.impact.reuse | ConvertTo-Json -Depth 8
```

先检查命令退出状态和 JSON 的 ok。修改头文件后，source 直接变化，filter 的输入假设需复查，clock 在已声明依赖的传播范围外。重新构建后，只有满足下述条件的 clock 才能带入上版装载记录。filter 的程序字节即使未变，仍要检查上游值域和新鲜度。示例中的预算与任务成本是演示条件，不能推出硬件 WCET。

## 判读影响范围

`ss impact --json` 的结果在 data，`ss report --json` 和 `ss verify --json` 中的结果在 data.impact。模拟器与目标构建各自使用独立目录，通过 --simulation 选择模拟器。下面的集合可以重叠。

|字段|使用方法|
|---|---|
|kind|pre_build_estimate 根据当前输入和旧依赖估算。post_link 已有重新链接的制品。估算阶段没有新 ELF，禁止带入上版检查结果|
|direct、added、removed|按应用名对照新旧工程。检查新增、删除、配置项、本地源文件、编译器依赖、应用生成输入和无法解释的二进制变化。删除的名字保留在变更清单中|
|interface_affected|检查端口契约、消息宽度与版本、主题、数据接收、背压、监督和故障通知。旧边和新边一起传播，删除连接也会产生复查项|
|resource_time_affected|检查同一设备的授权、无固定窗口时的同核竞争、预算与调度设置、共享服务、时钟和平台变化。时间或资源契约变化会保守扩大同核复查范围|
|graph、paths|graph 列出两版声明的关系，paths 记录搜索首次抵达下游应用的路径。双向关系和环不会导致重复遍历|
|affected、outside_detected_scope|在当前应用集合内互斥且完整。full 表示所有当前应用都要复查。范围外只表示从已登记的依赖中没有发现传播路径|
|changed_project_inputs、changed_sdk_inputs、changed_generated_inputs|分别查看源文件与头文件、SDK 树、生成配置与链接输入。应用私有的预处理展开文件也会比对|
|changed_component_images、unchanged_component_images、changed_component_elfs|前两项比较独立分区的 BIN。第三项另列 ELF 变化。装载字节相同仍需核对 ELF、依赖和接口|
|review、global_reasons、mandatory_checks|full 表示全局复查，dependency_closure 表示按依赖传播，global_checks_only 表示未发现局部改动。三种情况都执行当前模式要求的全局检查|

应用增删、顺序、分区或栈地址、时钟与设备、CPU 窗口、内核映像、SDK、编译器调用及无法归属的输入发生变化时扩大复查。无独立 MPU 链接边界的工程也会扩大复查。未跟踪的电气耦合、缓存竞争、外部消息流和应用私有协议仍需集成方检查。

## 只带入独立应用的装载事实

候选在 `reuse.candidates`，实际带入的应用在 `reuse.reused`。`evidence_reused` 为真时，`reuse.records` 保存从上版独立解码记录取得的分区、Flash 映像长度、私有数据与 BSS 字节数、栈预留量及 ELF/BIN 标识。栈预留量不能代表运行时栈峰值。上述记录只适用于 `isolated_application_load_facts`。

1. 选择完整的上版清单，核对文件、解析后的工程、工具记录、内核装载区、应用名及 ELF/BIN 身份。交叉读取编译器 .d 文件，检查源、头、SDK 和生成依赖的集合。依赖路径仅用于核对逻辑名称，检查器不从旧机路径加载源文件。
2. 要求两版配置完全一致，均为目标固件、启用 MPU 且具备独立应用 ELF。旧版比较身份、工具配置、命令、内核、布局和生成输入须适用。全局复查时不选候选应用。受接口或资源传播影响的应用不能入选。
3. 对每个候选检查应用依赖与身份。使用当前工具策略，分别从两版文件重解码 ELF、BIN、HEX 和应用嵌入位置，核对应用行。直接比较两份应用 ELF 和 BIN 的实际字节。只在全部条件成立时引用上版装载事实。应用行为、系统时序、外设、实板结果、Lean 结论及整机可靠性均不复用。
4. 查询时重新计算适用范围。上版不存在、被更改或无法核对时，报告完整复查且不沿用已存复用字段。具备完整可对照材料时，旧结论与独立重算不符会触发 SS456。当前制品本身的清单或文件不一致会触发 SS452，构建中源文件、配置或已比对的输出文件发生变更会触发 SS453，输入过时会触发 SS454，当前工具与证据不符会触发 SS455。

## 交付与重放

`.ss/build` 存放当前目标制品，`.ss/build.previous` 是可选的上版对照。导出单版时保留项目输入、对应修订的 SDK、.generated、.complete、evidence.json 和其中 files 列出的文件。原构建目录里的 impact.json 与 report.json 是生成时的记录。使用当前命令的输出判断此刻可复用的范围。摘要用于定位版本及发现不一致，不能鉴定提交者身份。跨机使用还需核对 SDK 来源、固定工具版本和运行库身份。

```powershell
cargo test --locked --offline -p ss-cli impact::
python tests/host/incremental.py
```

主机测试在临时副本中检查添加和删除、同名端口改长度或版本、共享设备、调度条件、SDK、工具链、头文件、生成表和两版应用字节，还会重算摘要后注入不一致，并把当前制品单独导出复验。测试不连接开发板。
