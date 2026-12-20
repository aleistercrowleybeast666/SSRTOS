# SSRTOS 本轮复核

在仓库根目录运行。以下命令不使用探针，不修改板卡。离线重放证明归档内部一致，无法替代在指定硬件上的新实验。

|命令|核对内容|
|---|---|
|`python tests/acceptance/replay.py --json`|程序和配置摘要、CPU 与芯片、目标范围、读回、受测状态、进展、预期故障、失败现场、回绕、模型与静态结果的保留范围|
|`python tests/host/checkpoint_replay.py`|37 个现场、元数据、计费及恢复反例，另有 4 个 JSON 与索引反例|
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
