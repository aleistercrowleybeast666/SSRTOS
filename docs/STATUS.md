# 工程状态

起点为空目录。已初始化本地仓库。当前未接入已确认的测试板。没有真实硬件结果，也没有正式 Protected 或功能安全认证。各阶段验证分项记录在下方。

## A · 工程基础

已实现工作区、公共 ABI、时间/区域类型、双 TOML 解析与校验、JSON Schema 导出、移植契约和测试入口。Rust 1.90.0 主机 5 项测试通过，ss-core 通过 thumbv7em-none-eabihf 检查。主机 GCC 和 ARM GNU 14.3 通过 ABI 静态断言。Clippy 无警告。Lean 仅建立项目，待执行。下一步验证 F407 参考调度与混合 ABI。
