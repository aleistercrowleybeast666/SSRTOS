# 工程状态

[使用指南](README.md) · [本轮验收](acceptance/README.md) · [已知问题](KNOWN_ISSUES.md) · [研发记录索引](history/README.md)

- `system.toml` 决定 Standard 或 Protected。可直接构建、校验、仿真和烧录受支持的配置。版本成熟度由 Git 和发布流程管理。
- 本轮把 OS 功能与 OS 保护分开记录。P0 为 F407VE、G474RC 和 H743ZI，P1 为 F103C8 交叉构建与 CPU 代理。其他移植以静态契约为主。
- 物理 Protected 使用独立高精度计费和硬件比较触发。窗口、开销和中断仍有条件假设。样本峰值无法给出任意工程的硬件上界。
- 产品整机时限、应用正确性、第三方硬件和环境鉴定由集成方负责。未获得正式认证。

## 研发检查点

[运行模式、内核、设备与首轮回归](history/R1-kernel.md) · [R1 之前](history/STATUS-pre-R1.md)

以下为本阶段的增量记录。

## R1-E1 · 以创建工程、上板和应用开发重排入口

README、docs/README.md 和应用教程把工程用法与历史记录分开，旧检查点转入 docs/history。tests/host/tutorial.py 从文档原样提取 TOML 和 C 线程，F407VE components 构建与独立校验、QEMU 原模板断言及仿真校验通过。目标 ELF d58c59b2be7798d898d7a18c855b244bbe1e689b7520bdb598dafdaffa13c276，8720 B Flash、8264 B RAM。新线程时限未由该断言验证。端口静态和交叉检查已复测，27 项源码变异、2 项类型或依赖变异、8 项汇编或链接变异均拒绝。

## R1-D13 · 三板检查重启残留与持锁重建

1e35351 的 lifecycle 在三个 P0 目标上均检查到暂停保留标记、故障停止后重新启动、显式重启和停止后再启动的初始状态。三次 lock_trace 各记录 512 段，启用跨轮次 SWD 采样拦截。F407VE、G474RC、H743ZI 的 PendSV 屏蔽段实测峰值分别为 34194、35560、84619 个 TIM5 计数，均未观测到合并节拍，两块 M4 峰值仍长于一个节拍。D13 入账后离线回放 31 文件，192 个历史通过、8 个历史失败。

## R1-B10 · 向 EABI 传递已核对的 RAM 与栈对齐

MPU 端按字计数填充和清零，保留同样的逐字节 0xa5 与 0x00 模式。只读表的尺寸经 32 B 倍数检查，空闲栈 256 B 且 8 B 对齐。非 MPU 路径不变。F407VE lock_trace 目标构建、Lean 和独立复核通过，ELF 选用 __aeabi_memset4，Flash 80466 B、RAM 83816 B。计时和目标运行结果另记。

## R1-B11 · 缩短 MPU 重启的块填充

分支候选以每轮两次 STMIA 写 32 字节，入口检查指针对齐、长度与溢出，使用 MSP 额外 8 B，非 MPU 不链接。tests/host/fill_blocks.py 直接链接 entry.S，M4 与 M7 QEMU 各检查 90 个长度、模式与屏蔽组合及 4 个变异，验证尾部、前后边界、R4–R11、SP 和 PRIMASK。F407VE lock_trace 构建、Lean 和独立复核通过。仿真未给出实物耗时。
