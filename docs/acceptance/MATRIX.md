# SSRTOS 分范围验收

[开发入口](../README.md) · [验收操作](../../tests/acceptance/README.md) · [当前检查索引](../../tests/acceptance/validation/current.json) · [原始矩阵](README.md)

从 `7505178dc755` 开始。下表覆盖旧版 94 项和新增契约。冻结清单中 57 个内核、IPC、上下文、MPU 与 Lean 输入已逐文件比对。
冻结比对只允许平台选择中断向量序号，异常和切换指令逐字节核对。当前列只认下表明确列出的范围。旧结论用于定位，不自动转给新固件。改动证据所依赖的输入后须重新检查，缺证记 UNKNOWN。已验证子集不能外推到其他配置。

| 范围 | PASS | FAIL | UNKNOWN | N/A | 用途 |
| --- | ---: | ---: | ---: | ---: | --- |
| [A OS 功能](#a) | 0 | 0 | 53 | 3 | 常规功能发布按声明的平台、模式和可选能力逐项验收。外部链路要有实际对端。 |
| [B OS 自身保护](#b) | 0 | 0 | 42 | 1 | Protected 在 A 之外还需满足对应的隔离与恢复契约。必要能力缺失必须明确拒绝。 |
| [C 性能、时序与稳定性](#c) | 0 | 0 | 9 | 0 | 只有在工程声明相关指标时才按其约定验收。采样、估计、条件上界和严格上界分开。 |
| [D 工程质量、复用及可复现性](#d) | 0 | 0 | 12 | 0 | 按声明检查质量、工程评估和复用资料。Protected 现有配置证明与静态、增量和制品检查由 B 强制执行。 |
| [E 部署与整机](#e) | 0 | 0 | 0 | 5 | 产品团队负责设备、环境、应用、整机和认证。这里不对具体产品判为通过。 |

常规版本满足所声明的 A 项，Protected 还必须满足相应的 B 项。对所选范围，任何 FAIL 均失败，必要项 UNKNOWN 不能通过。N/A 不计为通过，不按总分放行。

严格数学证明和完整处理器建模只列在[研究附录](#research)，不进入 A–E 的计数或普通版本判定。具体承诺的时限和隔离条件仍须核对，缺少足以支撑该承诺的证据时不能宣称通过。现有 Lean 配置回归属于 B35。

F44 的原始命令逐字节等同比较退役。D01 沿用 F45 的根目录替换，保留参数与链接顺序、输入与制品摘要。P13 逐设备列出义务。P24、P25 的机制见 B15–B23，测量见 C，严格证明另列。P33、P41、P43 与独立签审不作为普通构建条件。P44 的基础检查、独立审核和认证分列。

## 当前适用证据

- <a id="run-m4-clocks"></a>[m4-clocks](../../tests/acceptance/validation/clock-m4.json) · UNKNOWN，输入已变，原记录 PASS · F407VE、G474RC 各 5 次实板。Standard 的 HSI 与 PLL 核心通信、PLL 片内定时器，Protected 的 HSI 与 PLL 分账各 512 段。只覆盖给定配置和制品。

<a id="a"></a>
## A OS 功能

常规功能发布按声明的平台、模式和可选能力逐项验收。外部链路要有实际对端。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="a01"></a>A01 | 启动与计时 | [F01 PASS](FUNCTIONS.md#f01) | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="a02"></a>A02 | 抢占与上下文 | [F02 PASS](FUNCTIONS.md#f02) | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="a03"></a>A03 | 就绪队列和时间片 | [F03 PASS](FUNCTIONS.md#f03) | **UNKNOWN** | 缺适用记录 |
| <a id="a04"></a>A04 | 睡眠与唤醒 | [F04 PASS](FUNCTIONS.md#f04) | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="a05"></a>A05 | 周期与截止 | [F05 PASS](FUNCTIONS.md#f05) | **UNKNOWN** | 缺适用记录 |
| <a id="a06"></a>A06 | 应用生命周期 | [F06 PASS](FUNCTIONS.md#f06) | **UNKNOWN** | 缺适用记录 |
| <a id="a07"></a>A07 | 静态资源 | [F07 PASS](FUNCTIONS.md#f07) | **UNKNOWN** | 缺适用记录 |
| <a id="a08"></a>A08 | Standard 有界动态资源 | [F08 PASS](FUNCTIONS.md#f08) | **UNKNOWN** | 缺适用记录 |
| <a id="a09"></a>A09 | 应用内块池 | [F09 PASS](FUNCTIONS.md#f09) | **UNKNOWN** | 缺适用记录 |
| <a id="a10"></a>A10 | 互斥锁与继承 | [F10 PASS](FUNCTIONS.md#f10) | **UNKNOWN** | 缺适用记录 |
| <a id="a11"></a>A11 | 信号量、通知和队列 | [F11 PASS](FUNCTIONS.md#f11) | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="a12"></a>A12 | 事件与等待集合 | [F12 PASS](FUNCTIONS.md#f12) | **UNKNOWN** | 缺适用记录 |
| <a id="a13"></a>A13 | Stream 与消息 | [F13 PASS](FUNCTIONS.md#f13) | **UNKNOWN** | 缺适用记录 |
| <a id="a14"></a>A14 | 应用端口、直连与总线 | [F14 PASS](FUNCTIONS.md#f14) | **UNKNOWN** | 缺适用记录 |
| <a id="a15"></a>A15 | 定长结构体互通 | [F15 PASS](FUNCTIONS.md#f15) | **UNKNOWN** | 缺适用记录 |
| <a id="a16"></a>A16 | 单写多读 | [F16 PASS](FUNCTIONS.md#f16) | **UNKNOWN** | 缺适用记录 |
| <a id="a17"></a>A17 | 跨应用裸共享指针 | [F17 N/A](FUNCTIONS.md#f17) | **N/A** | 范围外 |
| <a id="a18"></a>A18 | 授权和资源推导 | [F18 PASS](FUNCTIONS.md#f18) | **UNKNOWN** | 缺适用记录 |
| <a id="a19"></a>A19 | 社区驱动包 | [F19 PASS](FUNCTIONS.md#f19) | **UNKNOWN** | 缺适用记录 |
| <a id="a20"></a>A20 | GPIO 与片上路由 | [F20 PASS](FUNCTIONS.md#f20) | **UNKNOWN** | 缺适用记录 |
| <a id="a21"></a>A21 | 连续 SPI 与组合 I²C | [F21 PASS](FUNCTIONS.md#f21) | **UNKNOWN** | 缺适用记录 |
| <a id="a22a"></a>A22a | F407 I²C2 屏幕地址、指令与数据应答及总线释放 | [F22 UNKNOWN](FUNCTIONS.md#f22) | **UNKNOWN** | 缺适用记录 |
| <a id="a22b"></a>A22b | H743 板载 QUADSPI 间接单线访问、识别与读回 | [F22 UNKNOWN](FUNCTIONS.md#f22) | **UNKNOWN** | 缺适用记录 |
| <a id="a22c"></a>A22c | 外部通用 SPI 与 I²C 组合读写及电气时序 | [F22 UNKNOWN](FUNCTIONS.md#f22) | **UNKNOWN** | 缺适用记录 |
| <a id="a23"></a>A23 | UART 事务 | [F23 PASS](FUNCTIONS.md#f23) | **UNKNOWN** | 缺适用记录 |
| <a id="a24"></a>A24 | USART2 TX DMA | [F24 PASS](FUNCTIONS.md#f24) | **UNKNOWN** | 缺适用记录 |
| <a id="a25"></a>A25 | 内部模拟量 | [F25 PASS](FUNCTIONS.md#f25) | **UNKNOWN** | 缺适用记录 |
| <a id="a26"></a>A26 | 定时器 | [F26 PASS](FUNCTIONS.md#f26) | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="a27"></a>A27 | FDCAN 内部回环 | [F27 PASS](FUNCTIONS.md#f27) | **UNKNOWN** | 缺适用记录 |
| <a id="a28"></a>A28 | 外部串口与 CAN | [F28 UNKNOWN](FUNCTIONS.md#f28) | **UNKNOWN** | 缺适用记录 |
| <a id="a29"></a>A29 | SD 只读路径 | [F29 PASS](FUNCTIONS.md#f29) | **UNKNOWN** | 缺适用记录 |
| <a id="a30"></a>A30 | 外接 SD 卡 | [F30 UNKNOWN](FUNCTIONS.md#f30) | **UNKNOWN** | 缺适用记录 |
| <a id="a31"></a>A31 | 可选服务 | [F31 PASS](FUNCTIONS.md#f31) | **UNKNOWN** | 缺适用记录 |
| <a id="a32"></a>A32 | Shell 与调试 | [F32 PASS](FUNCTIONS.md#f32) | **UNKNOWN** | 缺适用记录 |
| <a id="a33"></a>A33 | 应用控制与授权 | [F33 PASS](FUNCTIONS.md#f33) | **UNKNOWN** | 缺适用记录 |
| <a id="a34"></a>A34 | 在线观察 | [F34 PASS](FUNCTIONS.md#f34) | **UNKNOWN** | 缺适用记录 |
| <a id="a35"></a>A35 | 文件、网络与升级子集 | [F35 PASS](FUNCTIONS.md#f35) | **UNKNOWN** | 缺适用记录 |
| <a id="a36"></a>A36 | 未实现的产品功能 | [F36 N/A](FUNCTIONS.md#f36) | **N/A** | 范围外 |
| <a id="a37"></a>A37 | 统一 CLI | [F37 PASS](FUNCTIONS.md#f37) | **UNKNOWN** | 缺适用记录 |
| <a id="a38"></a>A38 | SSStudio | [F38 PASS](FUNCTIONS.md#f38) | **UNKNOWN** | 缺适用记录 |
| <a id="a39"></a>A39 | VS Code | [F39 PASS](FUNCTIONS.md#f39) | **UNKNOWN** | 缺适用记录 |
| <a id="a40"></a>A40 | IOC 与 SVD | [F40 PASS](FUNCTIONS.md#f40) | **UNKNOWN** | 缺适用记录 |
| <a id="a41"></a>A41 | 开发教程和模板 | [F41 PASS](FUNCTIONS.md#f41) | **UNKNOWN** | 缺适用记录 |
| <a id="a42"></a>A42 | C / Rust 混合 | [F42 PASS](FUNCTIONS.md#f42) | **UNKNOWN** | 缺适用记录 |
| <a id="a43"></a>A43 | 裁剪与用量 | [F43 PASS](FUNCTIONS.md#f43) | **UNKNOWN** | 缺适用记录 |
| <a id="a47"></a>A47 | M3 适配 | [F47 PASS](FUNCTIONS.md#f47) | **UNKNOWN** | 缺适用记录 |
| <a id="a48"></a>A48 | 开发者移植入口 | [F48 PASS](FUNCTIONS.md#f48) | **UNKNOWN** | 缺适用记录 |
| <a id="a49"></a>A49 | 其他 CPU 与实板 | [F49 N/A](FUNCTIONS.md#f49) | **N/A** | 范围外 |
| <a id="a50"></a>A50 | 平台插件、能力发现与芯片差异诊断 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="a51"></a>A51 | 静态时钟树、定时器频率及启动读回 | 新增 | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="a52"></a>A52 | 同一应用源文件在三板配置间切换 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="a53"></a>A53 | 异步存储请求、容量、超时与唯一所有者 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="a54"></a>A54 | 日志、故障记录与实验数据的背压和独立容量 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="a55"></a>A55 | IOC 再导入与人工修改冲突处理 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="a56"></a>A56 | 明确选择的 HAL / LL 组件与保留资源 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="a57"></a>A57 | 实际文件编辑和构建诊断 | 新增 | **UNKNOWN** | 缺适用记录 |

<a id="b"></a>
## B OS 自身保护

Protected 在 A 之外还需满足对应的隔离与恢复契约。必要能力缺失必须明确拒绝。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="b01"></a>B01 | 内核与应用 | [P01 PASS](PROTECTION.md#p01) | **UNKNOWN** | 缺适用记录 |
| <a id="b02"></a>B02 | 应用之间 | [P02 PASS](PROTECTION.md#p02) | **UNKNOWN** | 缺适用记录 |
| <a id="b03"></a>B03 | 栈底和异常帧 | [P03 PASS](PROTECTION.md#p03) | **UNKNOWN** | 缺适用记录 |
| <a id="b04"></a>B04 | SVC 与访问权限 | [P04 PASS](PROTECTION.md#p04) | **UNKNOWN** | 缺适用记录 |
| <a id="b05"></a>B05 | 寄存器访问 | [P05 PASS](PROTECTION.md#p05) | **UNKNOWN** | 缺适用记录 |
| <a id="b06"></a>B06 | IPC 和共享读者 | [P06 PASS](PROTECTION.md#p06) | **UNKNOWN** | 缺适用记录 |
| <a id="b08"></a>B08 | 可信边界 | [P08 PASS](PROTECTION.md#p08) | **UNKNOWN** | 缺适用记录 |
| <a id="b09"></a>B09 | 片内设备与 IRQ | [P09 PASS](PROTECTION.md#p09) | **UNKNOWN** | 缺适用记录 |
| <a id="b10"></a>B10 | TX DMA 所有权 | [P10 PASS](PROTECTION.md#p10) | **UNKNOWN** | 缺适用记录 |
| <a id="b11"></a>B11 | H743 缓存 | [P11 PASS](PROTECTION.md#p11) | **UNKNOWN** | 缺适用记录 |
| <a id="b12"></a>B12 | 分步事务 | [P12 PASS](PROTECTION.md#p12) | **UNKNOWN** | 缺适用记录 |
| <a id="b13a"></a>B13a | USART2 TX DMA 取消、排空、超时隔离与跨代复用 | [P13 UNKNOWN](PROTECTION.md#p13) | **UNKNOWN** | 缺适用记录 |
| <a id="b13b"></a>B13b | SPI 和 I²C 分步事务取消、释放总线和重新授权 | [P13 UNKNOWN](PROTECTION.md#p13) | **UNKNOWN** | 缺适用记录 |
| <a id="b13c"></a>B13c | 串口收发、接收中断与旧缓冲清理 | [P13 UNKNOWN](PROTECTION.md#p13) | **UNKNOWN** | 缺适用记录 |
| <a id="b13d"></a>B13d | ADC 转换终止、超时票据和旧代清理 | [P13 UNKNOWN](PROTECTION.md#p13) | **UNKNOWN** | 缺适用记录 |
| <a id="b13e"></a>B13e | 片内定时器的停用、挂起中断与重启 | [P13 UNKNOWN](PROTECTION.md#p13) | **UNKNOWN** | 缺适用记录 |
| <a id="b13f"></a>B13f | GPIO 交还及保持电平的明确边界 | [P13 UNKNOWN](PROTECTION.md#p13) | **UNKNOWN** | 缺适用记录 |
| <a id="b13g"></a>B13g | CAN / FDCAN 发送与错误状态清理 | [P13 UNKNOWN](PROTECTION.md#p13) | **UNKNOWN** | 缺适用记录 |
| <a id="b13h"></a>B13h | SDMMC、外置 Flash 各自的已授权路径和失败后复用 | [P13 UNKNOWN](PROTECTION.md#p13) | **UNKNOWN** | 缺适用记录 |
| <a id="b15"></a>B15 | 预算硬件要求 | [P15 PASS](PROTECTION.md#p15) | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="b16"></a>B16 | 线程与应用分账 | [P16 PASS](PROTECTION.md#p16) | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="b17"></a>B17 | 超额处置 | [P17 PASS](PROTECTION.md#p17) | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="b18"></a>B18 | 固定窗与补充 | [P18 PASS](PROTECTION.md#p18) | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="b19"></a>B19 | 时钟回绕 | [P19 PASS](PROTECTION.md#p19) | **UNKNOWN** | 缺适用记录 |
| <a id="b20"></a>B20 | 静态时钟限制与计数可表示性 | [P20 PASS](PROTECTION.md#p20) | **UNKNOWN** | 缺适用记录 |
| <a id="b21"></a>B21 | 分步外设与调度 | [P21 PASS](PROTECTION.md#p21) | **UNKNOWN** | 缺适用记录 |
| <a id="b22"></a>B22 | 等待与容量 | [P22 PASS](PROTECTION.md#p22) | **UNKNOWN** | 缺适用记录 |
| <a id="b23"></a>B23 | 算法工作量 | [P23 PASS](PROTECTION.md#p23) | **UNKNOWN** | 缺适用记录 |
| <a id="b27"></a>B27 | 故障归属与保存 | [P27 PASS](PROTECTION.md#p27) | **UNKNOWN** | 缺适用记录 |
| <a id="b28"></a>B28 | 继续与重建 | [P28 PASS](PROTECTION.md#p28) | **UNKNOWN** | 缺适用记录 |
| <a id="b29"></a>B29 | 重启风暴 | [P29 PASS](PROTECTION.md#p29) | **UNKNOWN** | 缺适用记录 |
| <a id="b30"></a>B30 | 持锁故障和移交 | [P30 PASS](PROTECTION.md#p30) | **UNKNOWN** | 缺适用记录 |
| <a id="b31"></a>B31 | 在途故障与代数 | [P31 PASS](PROTECTION.md#p31) | **UNKNOWN** | 缺适用记录 |
| <a id="b32"></a>B32 | 其他应用持续运行 | [P32 PASS](PROTECTION.md#p32) | **UNKNOWN** | 缺适用记录 |
| <a id="b34"></a>B34 | 强制配置 | [P34 PASS](PROTECTION.md#p34) | **UNKNOWN** | 缺适用记录 |
| <a id="b35"></a>B35 | Protected 既有配置与 Lean 回归、O0、禁 LTO、影响分析及制品核查 | [P35 PASS](PROTECTION.md#p35) | **UNKNOWN** | 缺适用记录 |
| <a id="b37"></a>B37 | 独立应用与影响 | [P37 PASS](PROTECTION.md#p37) | **UNKNOWN** | 缺适用记录 |
| <a id="b38"></a>B38 | 同制品复用 | [P38 PASS](PROTECTION.md#p38) | **UNKNOWN** | 缺适用记录 |
| <a id="b39"></a>B39 | 移植契约 | [P39 PASS](PROTECTION.md#p39) | **UNKNOWN** | 缺适用记录 |
| <a id="b40"></a>B40 | F103 Protected | [P40 N/A](PROTECTION.md#p40) | **N/A** | 范围外 |
| <a id="b46"></a>B46 | 预算时钟与 CPU 异频、时钟不符拒绝和专用资源互斥 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="b47"></a>B47 | 混合实时性类别保留预算、静态资源、权限与故障边界 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="b48"></a>B48 | 服务设备独占、授权和跨应用请求边界 | 新增 | **UNKNOWN** | 缺适用记录 |

<a id="c"></a>
## C 性能、时序与稳定性

只有在工程声明相关指标时才按其约定验收。采样、估计、条件上界和严格上界分开。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="c01"></a>C01 | 预算耗尽至结算的实测超额 | [P24 UNKNOWN](PROTECTION.md#p24) | **UNKNOWN** | [m4-clocks](#run-m4-clocks) |
| <a id="c03"></a>C03 | 八项实时性测量的覆盖范围 | [P25 UNKNOWN](PROTECTION.md#p25) | **UNKNOWN** | 缺适用记录 |
| <a id="c05"></a>C05 | 声明干扰和执行成本下的条件实时分析 | [P26 PASS](PROTECTION.md#p26) | **UNKNOWN** | 缺适用记录 |
| <a id="c06"></a>C06 | 长时进展与 H743 历史计数回退 | [P33 UNKNOWN](PROTECTION.md#p33) | **UNKNOWN** | 缺适用记录 |
| <a id="c08"></a>C08 | H743 性能采样与缓存影响 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="c09"></a>C09 | F407 ADC 新样本及历史异常跟踪 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="c10"></a>C10 | 相同负载的资源和时序差异 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="c11"></a>C11 | 系统调用、IRQ、阻塞和调度开销的测量条件与结果 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="c12"></a>C12 | 对已承诺的时限、预算或服务供应逐项核查条件和余量 | 新增 | **UNKNOWN** | 缺适用记录 |

<a id="d"></a>
## D 工程质量、复用及可复现性

按声明检查质量、工程评估和复用资料。Protected 现有配置证明与静态、增量和制品检查由 B 强制执行。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="d01"></a>D01 | 跨目录等价构建，比较有效输入、命令顺序、工具链、资源和 ELF | [F44 FAIL](FUNCTIONS.md#f44) · [F45 PASS](FUNCTIONS.md#f45) | **UNKNOWN** | 缺适用记录 |
| <a id="d02"></a>D02 | 公共内核和移植的类型、依赖、汇编及链接检查 | [F46 PASS](FUNCTIONS.md#f46) | **UNKNOWN** | 缺适用记录 |
| <a id="d03"></a>D03 | 模型与真实实现的差分检查 | [P36 PASS](PROTECTION.md#p36) | **UNKNOWN** | 缺适用记录 |
| <a id="d05"></a>D05 | 公共源码复杂度和复核范围 | [P42 PASS](PROTECTION.md#p42) | **UNKNOWN** | 缺适用记录 |
| <a id="d06"></a>D06 | 移植与 SDK 超限函数和影响清单，保留参考值 15 | [P43 FAIL](PROTECTION.md#p43) | **UNKNOWN** | 缺适用记录 |
| <a id="d07"></a>D07 | 基础构建、类型、格式与静态质量检查 | [P44 UNKNOWN](PROTECTION.md#p44) | **UNKNOWN** | 缺适用记录 |
| <a id="d08"></a>D08 | 独立审核、MC/DC 和工具链来源保证 | [P44 UNKNOWN](PROTECTION.md#p44) | **UNKNOWN** | 缺适用记录 |
| <a id="d09"></a>D09 | 软件需求、架构、实现、用例和结果双向追踪 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="d10"></a>D10 | 缺陷状态、影响、根因、处置和复验记录 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="d11"></a>D11 | 已测范围、未覆盖路径及测试适用性 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="d12"></a>D12 | 工具身份、有效输入、配置管理与 ELF、HEX、BIN 对应关系 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="d13"></a>D13 | 参考平台限制、变更影响及第三方复用说明 | 新增 | **UNKNOWN** | 缺适用记录 |

<a id="e"></a>
## E 部署与整机

产品团队负责设备、环境、应用、整机和认证。这里不对具体产品判为通过。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="e01"></a>E01 | 应用内部错误与算法正确性 | [P07 N/A](PROTECTION.md#p07) | **N/A** | 集成方 |
| <a id="e02"></a>E02 | 未知外设、外部不可逆副作用和板级安全状态 | [P13 UNKNOWN](PROTECTION.md#p13) | **N/A** | 集成方 |
| <a id="e03"></a>E03 | 第三方特权扩展及新增可信边界 | [P14 N/A](PROTECTION.md#p14) | **N/A** | 集成方 |
| <a id="e04"></a>E04 | 认证与工具资格 | [P44 UNKNOWN](PROTECTION.md#p44) | **N/A** | 集成方 |
| <a id="e05"></a>E05 | 应用 WCET、整机时限、环境适应性和系统认证 | [P45 N/A](PROTECTION.md#p45) | **N/A** | 集成方 |

<a id="research"></a>
## 研究附录

本附录沿用编号以保留原始映射。研究结论单独记录。UNKNOWN、FAIL 均不影响常规功能和保护机制验收。实测最大值不得当作 WCET，已有模型不自动覆盖指令和硬件。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="c02"></a>C02 | 声明条件下用户执行不超过 T + Δ 的严格数值界 | [P24 UNKNOWN](PROTECTION.md#p24) | **UNKNOWN** | 缺适用记录 |
| <a id="c04"></a>C04 | 八项时间指标的严格物理上界与 CPU 供应下界证明 | [P25 UNKNOWN](PROTECTION.md#p25) | **UNKNOWN** | 缺适用记录 |
| <a id="c07"></a>C07 | 可选的 G474 物理时间上界研究，含处理器、存储器、总线和干扰建模 | 新增 | **UNKNOWN** | 缺适用记录 |
| <a id="d04"></a>D04 | Lean 模型到 Rust、汇编及最终机器码的端到端细化证明 | [P41 UNKNOWN](PROTECTION.md#p41) | **UNKNOWN** | 缺适用记录 |
