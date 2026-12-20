# 第二类 · 操作系统保护

[验收导航](README.md) · [主机和模型](HOST.md) · [模板](TEMPLATES.md) · [时序](TIMING.md) · [缺口](CAPABILITIES.md)

**45 个判据**　PASS 34 · FAIL 1 · UNKNOWN 6 · N/A 4

每行单独判定。主机列包括该行所列的静态、构建、工具、模型、仿真或离线复核。板卡列仅对应所列实板工况，点击板名查当前 ELF、批次、观测和原始数据。主机项不要求新烧录时，板卡列为 N/A。对硬件缺证的项目保留 UNKNOWN。

同一判据需要多个结果时，先保留任何 FAIL，再检查 UNKNOWN。仅当适用项全部通过才为 PASS。全部不适用时为 N/A。行数用于定位工作，不计算综合通过率。

## 空间、特权与访问控制

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="p01"></a>**P01** 内核与应用 | 非特权访问内核 RAM 触发 MemManage，保留可用的故障字段。 | PASS | PASS | PASS | PASS | **PASS** | [H48](HOST.md#h48) · [protected_memory](TEMPLATES.md#protected_memory) · [说明](../PROTECTED.md) · 实板 `memory` |
| <a id="p02"></a>**P02** 应用之间 | 读另一应用 RAM 产生预期异常。独立监督线程继续工作。 | PASS | PASS | PASS | PASS | **PASS** | [H48](HOST.md#h48) · [说明](../PROTECTED.md) · 实板 `memory` |
| <a id="p03"></a>**P03** 栈底和异常帧 | 检查 32 B 守卫、异常时不可信帧、初始栈布局及边界错误。 | PASS | PASS | PASS | PASS | **PASS** | [制品指令](OBJECTS.md) · [H49](HOST.md#h49) · [H35](HOST.md#h35) · [ram](../../tests/acceptance/validation/ram_model.json) · [说明](../RAM_RESTART.md) · 实板 `memory` / `lifecycle` |
| <a id="p04"></a>**P04** SVC 与访问权限 | 核对非特权线程入口、系统调用编号、对象归属、调用者范围与无权限路径。 | PASS | PASS | PASS | PASS | **PASS** | [制品指令](OBJECTS.md) · [H03](HOST.md#h03) · [H04](HOST.md#h04) · [H45](HOST.md#h45) · [H01](HOST.md#h01) · [静态移植](../../tests/acceptance/validation/check-port-sources.json) · [说明](../PROTECTED.md) · 实板 `device` / `access` |
| <a id="p05"></a>**P05** 寄存器访问 | 未授权设备调用拒绝。直接读取 TIM2 时捕获异常地址，获准应用继续发布。 | PASS | PASS | PASS | PASS | **PASS** | [H45](HOST.md#h45) · [protected_device](TEMPLATES.md#protected_device) · [说明](../DEVICE_PERMISSIONS.md) · 实板 `device` |
| <a id="p06"></a>**P06** IPC 和共享读者 | 相同本地编号互不越权。核对拒绝、隔离队列、State、版本、停止后进度和代数。 | PASS | PASS | PASS | PASS | **PASS** | [H51](HOST.md#h51) · [H53](HOST.md#h53) · [H20](HOST.md#h20) · [protected_access](TEMPLATES.md#protected_access) · [protected_records](TEMPLATES.md#protected_records) · [应用专项](../../tests/acceptance/validation/applications.json) · [说明](../RECORD_PORTS.md) · 实板 `access` / `records` |
| <a id="p07"></a>**P07** 应用内部错误 | 共享同一地址空间的线程、合法缓冲区内的数据语义和任意用户算法不在应用间隔离承诺内。 | N/A | N/A | N/A | N/A | **N/A** | [说明](../SAFETY_MANUAL.md) |

## 设备、DMA 和可信范围

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="p08"></a>**P08** 可信边界 | 普通驱动包进入应用。检查独立应用接入、禁止不合规合并、过期权限、源码和清单冲突。 | PASS | N/A | N/A | N/A | **PASS** | [H29](HOST.md#h29) · [H44](HOST.md#h44) · [说明](../DRIVER_PACKAGES.md) |
| <a id="p09"></a>**P09** 片内设备与 IRQ | 检查独占、路由、中断号、优先级、保留资源、信号来源与静态设备授权。 | PASS | PASS | PASS | PASS | **PASS** | [H17](HOST.md#h17) · [H30](HOST.md#h30) · [H26](HOST.md#h26) · [H45](HOST.md#h45) · [说明](../DEVICE_PERMISSIONS.md) · 实板 `stepped` / `adc_window` |
| <a id="p10"></a>**P10** TX DMA 所有权 | 限定 USART2、内核暂存、在途故障、取消、超时、跨代复用、请求及通道状态。 | PASS | PASS | PASS | PASS | **PASS** | [H38](HOST.md#h38) · [dma](../../tests/acceptance/validation/dma_model.json) · [说明](../DMA_MODEL.md) · 实板 `dma` / `dma_recovery` |
| <a id="p11"></a>**P11** H743 缓存 | 核对启用配置、实际缓存行、暂存复制和通道完成，仅覆盖此内存布局和流向。 | PASS | N/A | N/A | PASS | **PASS** | [H07](HOST.md#h07) · [说明](../DRIVER_TIMING.md) · 实板 `dma` |
| <a id="p12"></a>**P12** 分步事务 | 检查 SPI / I²C 状态推进、收发权限、取消、忙与错误。实板覆盖片内 ADC 和无接线串口。 | PASS | PASS | PASS | PASS | **PASS** | [H25](HOST.md#h25) · [H26](HOST.md#h26) · [H29](HOST.md#h29) · [H27](HOST.md#h27) · [说明](../STEPPED_IO.md) · 实板 `stepped` / `io_trace` / `adc_trace` |
| <a id="p13"></a>**P13** 任意在途外设均已静止 | 对挂死总线、外设持续驱动、部分写入、外部副作用和所有 DMA 主设备尚无统一静止证明。 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | **UNKNOWN** | [说明](../DMA_MODEL.md) |
| <a id="p14"></a>**P14** 任意特权扩展 | 未授权第三方扩展不属于已验证的可信基。替换官方后端或引入特权插件须扩大复审范围。 | N/A | N/A | N/A | N/A | **N/A** | [说明](../SAFETY_MANUAL.md) |

## 时间与资源隔离

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="p15"></a>**P15** 预算硬件要求 | 三款 P0 强制使用 TIM5 和比较中断，拒绝占用、中断向量替换与不兼容休眠。 | PASS | PASS | PASS | PASS | **PASS** | [制品指令](OBJECTS.md) · [H30](HOST.md#h30) · [H03](HOST.md#h03) · [说明](../TIME_PROTECTION.md) · 实板 `quota` |
| <a id="p16"></a>**P16** 线程与应用分账 | 分派授权、切换按真实计数结算，一段只向实际线程及所属应用各记一次。同 tick 多次切换有记录。 | PASS | PASS | PASS | PASS | **PASS** | [区间证明](TRACE.md) · [H13](HOST.md#h13) · [H37](HOST.md#h37) · [meter](../../tests/acceptance/validation/meter_model.json) · [说明](../TIME_PROTECTION.md) · 实板 `quota` |
| <a id="p17"></a>**P17** 超额处置 | 故意死循环，检查比较到期、两级预算耗尽事件、暂停、重启和其他应用进度。 | PASS | PASS | PASS | PASS | **PASS** | [H13](HOST.md#h13) · [protected_timing](TEMPLATES.md#protected_timing) · [说明](../TIME_PROTECTION.md) · 实板 `quota` / `timing` |
| <a id="p18"></a>**P18** 固定窗与补充 | 工作窗口、空隙、跨帧、延迟推进、固定相位补充和到期处置与逐步模型对照。 | PASS | PASS | PASS | PASS | **PASS** | [区间证明](TRACE.md) · [H36](HOST.md#h36) · [calendar](../../tests/acceptance/validation/calendar_model.json) · [H37](HOST.md#h37) · [meter](../../tests/acceptance/validation/meter_model.json) · [H14](HOST.md#h14) · [说明](../TIME_PROTECTION.md) · 实板 `lock_trace` / `io_trace` / `adc_trace` |
| <a id="p19"></a>**P19** 时钟回绕 | 检查从最大值回到低数值的计费与调度模型及超出容许范围时的拒绝。实板自然回绕仅作为历史对照。 | PASS | N/A | N/A | N/A | **PASS** | [H37](HOST.md#h37) · [meter](../../tests/acceptance/validation/meter_model.json) · [H36](HOST.md#h36) · [calendar](../../tests/acceptance/validation/calendar_model.json) · [H13](HOST.md#h13) · [说明](../TIME_PROTECTION.md) |
| <a id="p20"></a>**P20** 时钟配置限制 | 核对 HSI、保留资源和重装值，拒绝不满足当前计费契约的配置。动态调频和任意深睡不在契约内。 | PASS | N/A | N/A | N/A | **PASS** | [H30](HOST.md#h30) · [H28](HOST.md#h28) · [H55](HOST.md#h55) · [说明](../TIME_PROTECTION.md) |
| <a id="p21"></a>**P21** 分步外设与调度 | 检查有负载时 SVC、异常及屏蔽区的有限样本，核对授权及超时后推进。 | PASS | PASS | PASS | PASS | **PASS** | [H14](HOST.md#h14) · [说明](../DRIVER_TIMING.md) · 实板 `io_trace` / `adc_trace` / `lock_trace` |
| <a id="p22"></a>**P22** 等待与容量 | 有界 IPC 组合、长事件链、阻塞超时、应用内块池耗尽、消息突发和满队列拒绝。 | PASS | PASS | PASS | PASS | **PASS** | [H01](HOST.md#h01) · [H50](HOST.md#h50) · [H51](HOST.md#h51) · [H53](HOST.md#h53) · [H52](HOST.md#h52) · [bus](TEMPLATES.md#bus) · [说明](../IPC_VERIFICATION.md) · 实板 `lock_recovery` |
| <a id="p23"></a>**P23** 算法工作量 | 核对继承传播步数、延期日历推进限制、RAM 重建区间和已列出的设备等待次数。分支有界不等于物理耗时已知。 | PASS | N/A | N/A | N/A | **PASS** | [H01](HOST.md#h01) · [H35](HOST.md#h35) · [ram](../../tests/acceptance/validation/ram_model.json) · [H36](HOST.md#h36) · [calendar](../../tests/acceptance/validation/calendar_model.json) · [说明](../RAM_RESTART.md) |
| <a id="p24"></a>**P24** 数值 T + Δ 保证 | 末次比较到结算仍缺最大等待、总线阻塞和异常干扰的联合上界。各板的实测超额只作样本。 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | **UNKNOWN** | [说明](../TIME_PROTECTION.md) |
| <a id="p25"></a>**P25** 八项硬件时间界限 | 中断、切换、不可抢占段、IPC、预算停止、窗口、故障恢复和 CPU 供应的物理界限逐项见时序报告。 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | **UNKNOWN** | [说明](../REALTIME.md) |
| <a id="p26"></a>**P26** 条件实时分析 | 给定约束下逐相位核对窗口、竞争工作与时限。少一周期或一纳秒、虚报最小供应等反例被拒绝。 | PASS | N/A | N/A | N/A | **PASS** | [H55](HOST.md#h55) · [H56](HOST.md#h56) · [H60](HOST.md#h60) · [H62](HOST.md#h62) · [H63](HOST.md#h63) · [说明](../REALTIME.md) |

## 故障检测、恢复和进展

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="p27"></a>**P27** 故障归属与保存 | 核对异常类别、PC、SP、状态、可用故障地址、代数及观测顺序。未信任失效栈中的 PC。 | PASS | PASS | PASS | PASS | **PASS** | [H07](HOST.md#h07) · [H64](HOST.md#h64) · [说明](../PROTECTED.md) · 实板 `memory` / `device` / `recovery` |
| <a id="p28"></a>**P28** 继续与重建 | 暂停后按原上下文继续，重启后按新代数初始化，检查旧数据、栈、空隙和通信清理。 | PASS | PASS | PASS | PASS | **PASS** | [H35](HOST.md#h35) · [ram](../../tests/acceptance/validation/ram_model.json) · [H06](HOST.md#h06) · [说明](../RAM_RESTART.md) · 实板 `lifecycle` |
| <a id="p29"></a>**P29** 重启风暴 | 连续两次自动重启后，第三次异常进入停止。监督者在故障后继续。 | PASS | PASS | PASS | PASS | **PASS** | [H52](HOST.md#h52) · [protected_recovery](TEMPLATES.md#protected_recovery) · [说明](../PROTECTED.md) · 实板 `recovery` |
| <a id="p30"></a>**P30** 持锁故障和移交 | 故障时撤销锁与等待关系，检查下一所有者、超时和重启后使用。 | PASS | PASS | PASS | PASS | **PASS** | [H15](HOST.md#h15) · [H14](HOST.md#h14) · [说明](../PROTECTED.md) · 实板 `lock_recovery` / `lock_trace` |
| <a id="p31"></a>**P31** 在途故障与代数 | 区分票据与代数。暂停保留、停止清理，失败时阻止复用，恢复后只有合法持有者可继续。 | PASS | PASS | PASS | PASS | **PASS** | [H38](HOST.md#h38) · [dma](../../tests/acceptance/validation/dma_model.json) · [H01](HOST.md#h01) · [说明](../DMA_MODEL.md) · 实板 `dma_recovery` |
| <a id="p32"></a>**P32** 其他应用持续运行 | 独立监督者及未停止的接收方必须跨采样持续推进，不能仅凭故障日志判定。 | PASS | PASS | PASS | PASS | **PASS** | [H11](HOST.md#h11) · [说明](../BENCH_RUNS.md) · 实板 `access` / `records` / `timing` / `lifecycle` / `lock_recovery` |
| <a id="p33"></a>**P33** 长时间进展 | H743 历史计数回退原因仍未知。三板本轮未做连续长测，断电或中断的片段不拼接。 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | **UNKNOWN** | [说明](../LONG_VERIFICATION.md) |

## 构建、模型和增量复查

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="p34"></a>**P34** 强制配置 | 缺少静态资源、MPU、权限、真实计费能力或必要验证时按具体约束拒绝。不以发行状态为条件。 | PASS | N/A | N/A | N/A | **PASS** | [H01](HOST.md#h01) · [H48](HOST.md#h48) · [H31](HOST.md#h31) · [H30](HOST.md#h30) · [说明](../PROTECTED.md) |
| <a id="p35"></a>**P35** 构建与制品 | Protected 检查 O0、LTO 关闭、工具链、Lean 和段表。独立复核记录表、权限表与比较向量。 | PASS | N/A | N/A | N/A | **PASS** | [制品指令](OBJECTS.md) · [H32](HOST.md#h32) · [H31](HOST.md#h31) · [H45](HOST.md#h45) · [H30](HOST.md#h30) · [应用专项](../../tests/acceptance/validation/applications.json) · [说明](../VERIFICATION.md) |
| <a id="p36"></a>**P36** 模型与实现对照 | Lean 库可构建。逐项对照计费、日历、DMA 及 RAM 区间模型和选定 Rust 路径。 | PASS | N/A | N/A | N/A | **PASS** | [区间证明](TRACE.md) · [H34](HOST.md#h34) · [H37](HOST.md#h37) · [meter](../../tests/acceptance/validation/meter_model.json) · [H36](HOST.md#h36) · [calendar](../../tests/acceptance/validation/calendar_model.json) · [H38](HOST.md#h38) · [dma](../../tests/acceptance/validation/dma_model.json) · [H35](HOST.md#h35) · [ram](../../tests/acceptance/validation/ram_model.json) · [说明](../VERIFICATION.md) |
| <a id="p37"></a>**P37** 独立应用与影响 | 区分源码、接口变化、资源与时限耦合、未变应用和全局检查。前次制品缺失或损坏时不可借用旧结论。 | PASS | N/A | N/A | N/A | **PASS** | [H01](HOST.md#h01) · [H32](HOST.md#h32) · [H17](HOST.md#h17) · [incremental](TEMPLATES.md#incremental) · [说明](../INCREMENTAL.md) |
| <a id="p38"></a>**P38** 同制品复用 | 对完整目标 ID、配置、工具链、ELF、用量和硬件声明核对。匹配的失败优先于同一工况的通过。 | PASS | N/A | N/A | N/A | **PASS** | [H12](HOST.md#h12) · [H11](HOST.md#h11) · [H42](HOST.md#h42) · [回放](../../tests/acceptance/validation/replay.json) · [八项换根](../../tests/acceptance/validation/rebuild.json) |
| <a id="p39"></a>**P39** 移植契约 | 独立检查 Rust 类型和依赖、目标汇编、链接、特权和计时。CPU 代理与板级验证另记。 | PASS | N/A | N/A | N/A | **PASS** | [H04](HOST.md#h04) · [H03](HOST.md#h03) · [静态移植](../../tests/acceptance/validation/check-port-sources.json) · [说明](../PORT_STATIC.md) |
| <a id="p40"></a>**P40** F103 Protected | 没有对应的完整保护适配。当前只支持 Standard，拒绝行为已在功能表 F47 检查。 | N/A | N/A | N/A | N/A | **N/A** | [说明](../F103.md) |
| <a id="p41"></a>**P41** 机器码完全对应 | 尚无从全部 Lean 语义经 Rust、汇编、工具链到最终硬件的端到端细化证明。 | UNKNOWN | N/A | N/A | N/A | **UNKNOWN** | [制品指令](OBJECTS.md) · [说明](../VERIFICATION.md) |

## 补充保证检查

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="p42"></a>**P42** 公共源码复杂度 | 本轮扫描的 core、kernel、app、comm、driver、dynamic 和 service 单个函数估计均不超过 15。 | PASS | N/A | N/A | N/A | **PASS** | [源码清单](../../tests/acceptance/validation/source_review.json) |
| <a id="p43"></a>**P43** 移植与 SDK 复杂度 | 按同一参考值 15 计算，ARM、STM32 与 SDK 仍有超限函数。属于维护指标，不能直接据此判定运行期隔离失效。 | FAIL | N/A | N/A | N/A | **FAIL** | [复杂度](../../tests/acceptance/validation/functions.csv) |
| <a id="p44"></a>**P44** 完整审查与覆盖 | unsafe 和汇编已有清单，尚缺逐项独立签审、当前制品 MC/DC 和工具链完整来源证明。 | UNKNOWN | N/A | N/A | N/A | **UNKNOWN** | [条件覆盖](COVERAGE.md) · [说明](../SAFETY_MANUAL.md) |
| <a id="p45"></a>**P45** 产品级要求 | 第三方应用正确性、整机调度、环境、辐射和行业认证由集成方另行处理。 | N/A | N/A | N/A | N/A | **N/A** | [说明](../SAFETY_MANUAL.md) |

[功能矩阵](FUNCTIONS.md) · [保护矩阵](PROTECTION.md) · [复现方法](../../tests/acceptance/README.md)
