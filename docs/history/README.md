# 研发历史与专题研究

[返回开发文档](../README.md) · [当前验收](../acceptance/README.md)

本页索引旧版证据、检查点与专题实验。原始报告、离线页面、脚本输入和摘要尽量保留原位置，便于逐版复现。旧版中对开发镜像、SS403、模板数、计费和证书的文字只描述对应修订。当前只有 Standard 和 Protected 两种模式，按工程配置构建。

## 查版本和记录

| 记录 | 用途 |
| --- | --- |
| [R1 运行模式、内核、驱动与实板](R1-kernel.md) · [更早记录](STATUS-pre-R1.md) | 查当时实现、失败、修复和测试条件 |
| [技术决策](../DECISIONS.md) · [路线记录](../ROADMAP.md) | 回顾取舍，按最新提交确认是否仍适用 |
| [早期版本复查](../REVIEW.md) · [离线页面](../REVIEW.html) · [历史模板记录](../EXAMPLE_RESULTS.md) | 原有版本和模板快照。使用原版命令需切回对应提交 |
| [早期实板实验](../TEST_REPORT.md) · [周期](../PERFORMANCE_HARDWARE.md) · [裁剪](../FOOTPRINT.md) · [IPC 组合](../IPC_SIZE.md) | 原始固件的观察与资源对照 |
| [首轮观察](../SOAK.md) · [独立复测](../ENDURANCE.md) · [长测计划](../LONG_VERIFICATION.md) | H743 回退、观察起止和中断，禁止拼接时长 |

## 深入研究

- [保证论证](../ASSURANCE_CASE.md)、[A26 差距](../ASSURANCE_GAP.md)、[离线筛选](../ASSURANCE_GAP.html)及[复核入口](../../tests/acceptance/README.md)保留研究时的假设和缺口。历史认证研究不改变普通构建条件。
- [模拟闭环](../CONTROL_LOOP.md)、[服务联测](../SERVICES.md)、[带载观测](../SERVICE_LOAD.md)、[唤醒延迟](../LATENCY.md)按对应 ELF 解读。
- [架构假设](../ARCHITECTURE_TIMING.md)、[目标组合](../ARCHITECTURE_TARGETS.md)、[调度轨迹](../SCHEDULER_TRACES.md)、[指令路径](../JOB_PATHS.md)、[仿真误差](../QEMU_METRICS.md)记录专题结果。旧架构实验不能扩展当前官方实板支持范围。
