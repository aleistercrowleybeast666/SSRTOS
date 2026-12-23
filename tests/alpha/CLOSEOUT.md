# v0.1.0-alpha.1 实板验证收尾记录

**2026-12-23，本地评估。** [验收矩阵](../../docs/acceptance/MATRIX.md)保留原编号和依赖。以下只看上轮九个未决项。通过只适用于列出的配置和工况。公开分发仍为 [HOLD](../../docs/LICENSE_REVIEW.md)。

## 九项结论

|编号|本轮|能复核的证据|边界与下一步|
|---|---|---|---|
|A22c|UNKNOWN|[B 板 I²C 屏幕写入](LINKS.md#首次失败修复与独立复验)和 [H7 板载 NOR 读取](FIELD30.md)完成|还缺独立通用 SPI 外设与 I²C 组合读写的协议对照。未访问 C 的无线总线。|
|A28|PASS|[外部 CAN 和双向 UART](FIELD30.md)、[双方确认位图和三板联合试验](LINKS.md)。UART 各方向校验 8,192 B。CAN 完成 4,096 次问答，含应用重启，另测过滤、拥塞和静默恢复。|限定现有帧交换。C 端是专用串口对端。不能承诺满载无损、所有总线关闭故障恢复或 12 小时 CAN 连续性。|
|A30|PASS|[H7](FIELD30.md) 和 [A](results/rerun-a.json) 的 Standard 镜像各读 LBA0 八次，共 4,096 B，分别为 344、315 tick。与独立裸机参照一致。|单线、PIO、重复单块。没有四线、连续多块命令或所有容量的结论。Protected 选用原生卡仍须 B13h。|
|B13h|UNKNOWN|[受限写入和恢复、双实例](FIELD30.md)、[读命令撤销、超时及应用重启](LINKS.md#撤销试验实测)、[NOR 未确认操作隔离](README.md#b13h-写入擦除确认和重启隔离)。|原生介质仍为 Experimental。移除、在途写入中断、介质内部忙状态和重新授权安全性仍需分介质验证。结果不明时禁止自动重发。|
|C03|UNKNOWN|[八项工程计时](../../docs/acceptance/ALPHA_TIMING.md)和[实物混合负载](NIGHT.md)。|区分计量点与完整路径。尚无完整中断入口到应用、全部不可抢占区间和有效 CPU 供应的无条件保证。|
|C06|UNKNOWN|[独立长测](NIGHT.md)中 H7、F4-B 通过，A、C 证据不满足原判据。|[历史 H743 计数回退](../../docs/SOAK.md)原因未定。需保留复位信息与独立时基再复核，禁止拼接。|
|C09|UNKNOWN|[串口、板内及两档 SWD 对照](MONITOR.md#f4-a-的第二次串口对照与在线访问模式)，Flash 错字 0/920，静态 SRAM 错字 1,090/1,840。|保留 WFI。使用串口、内部校验或停核双副本。另换调试链路交叉确认。未仅凭 SWD 异常判定 ADC 失效。|
|C12|UNKNOWN|[十组条件分析](../../docs/acceptance/ALPHA_SUPPLY.md)复核 6,400 个相位。混合负载最小余量 1 tick，额外的每帧中断成本可使其转负。|4 ms 示例仍依赖实际成本、最低频率、阻塞和干扰。OS 负责实施配置中的调度、预算和隔离，集成方负责核实具体负载。|
|D08|UNKNOWN|[覆盖、复杂度和复核表](../../docs/ALPHA_REVIEW.md)、[工具来源](results/origins32.json)。|保留未覆盖分支、MC/DC 缺口、133 个估算复杂度超过 15 的函数及工具来源限制。复核表为空，尚无独立审核。|

[旧合并记录](results/field-history.json)和[原制品、实板对端比对](endpoint_scope.py)可用于核对 A28、A30 的变化。未更改原要求。B 板卡槽的两次换卡和裸机故障单独保留，B 不参与读卡验收。没有连接或重刷 G474，只沿用符合条件的历史证据。原 G474RC 构建标识不等于独立 RCT6 实物验证。

## 变更与重验

* 修复 SD 传输处理和 CAN 分频后，[142 个构建](REBUILD31.md)中 127 个精确复用，另 15 个在对应硬件上复验。保留两次 H7 无样本采集错误和 A 的芯片修订号拒收。对应的四份轨迹复算不代表机器码正确性。
* 两份 H7 读卡试验的阶段标记不够严格。测试应用改为只在待撤销请求期间公布标记，再独立复验。两板均确认真实 CMD17 及后续恢复。未修改正式内核。
* 三板联测首次在 B 初始化 OLED 时失败。诊断中 6 tick 子请求时限不足，测试应用将初始化分成两笔、分作业执行。另一次 C 烧录中断未计入运行，独立重装后各板完成 48 轮。原应用预算、最大间隔和日志要求保持不变。
* 长测报告生成器纠正了 CAN 收到、忙和驱动错误的列顺序，并加入不同值的回归测试。原始记录的字节保持不变。完整时间、诊断镜像、计划异常、重启、余栈、计数进展、缺失组号和最后一次现场见[逐板报告](NIGHT.md)。
* Windows [安装后实板记录](results/installed34.json)覆盖 A 与 H7 的独立安装环境和开发流程。最终交付包逐项比对 CLI、SDK 与前端身份。预检包与重打包分别记录各自的 Git 修订。

## 本地复核

在配置好仓库工具环境后运行。以下命令只复核已有记录，不会连接探针。

```powershell
python scripts/check-alpha.py
python tests/acceptance/scope.py --assess Standard --include A28 A30
python tests/acceptance/scope.py --assess Protected --include A28
python tests/acceptance/scope.py --assess Protected --include A30
```

最后一项应因 B13h 返回非零。验收页可[按编号、代码和证据反查](../../docs/acceptance/CURRENT.html)。严格物理 WCET、全处理器建模、端到端细化、工具资格及产品认证另列。未作认证或独立审核声明。发布决定及待核权利见[预览说明](../../docs/ALPHA_RELEASE.md)。
