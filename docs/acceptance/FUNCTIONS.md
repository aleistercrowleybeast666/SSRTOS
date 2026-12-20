# 第一类 · 操作系统功能

[验收导航](README.md) · [主机和模型](HOST.md) · [模板](TEMPLATES.md) · [时序](TIMING.md) · [缺口](CAPABILITIES.md)

**49 个判据**　PASS 42 · FAIL 1 · UNKNOWN 3 · N/A 3

每行单独判定。主机列包括该行所列的静态、构建、工具、模型、仿真或离线复核。板卡列仅对应所列实板工况，点击板名查当前 ELF、批次、观测和原始数据。主机项不要求新烧录时，板卡列为 N/A。对硬件缺证的项目保留 UNKNOWN。

同一判据需要多个结果时，先保留任何 FAIL，再检查 UNKNOWN。仅当适用项全部通过才为 PASS。全部不适用时为 N/A。行数用于定位工作，不计算综合通过率。

## 启动、调度和资源

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="f01"></a>**F01** 启动与计时 | 内部时钟、复位向量、无外接引脚启动。两次完整采样之间线程有进展。 | PASS | PASS | PASS | PASS | **PASS** | [H07](HOST.md#h07) · [H59](HOST.md#h59) · [minimal](TEMPLATES.md#minimal) · 实板 `boot` / `core` |
| <a id="f02"></a>**F02** 抢占与上下文 | 多线程切换、浮点寄存器和消息传递。M4 / M7 汇编填充另有 CPU 仿真。 | PASS | PASS | PASS | PASS | **PASS** | [H49](HOST.md#h49) · [H06](HOST.md#h06) · [ipc](TEMPLATES.md#ipc) · [说明](../ARCHITECTURE.md) · 实板 `core` |
| <a id="f03"></a>**F03** 就绪队列和时间片 | 优先级与同级轮转按配置选择就绪线程。复查预留线程上限，不声称测得每次轮转耗时。 | PASS | N/A | N/A | N/A | **PASS** | [H01](HOST.md#h01) · [H58](HOST.md#h58) · [说明](../READY_QUEUE.md) |
| <a id="f04"></a>**F04** 睡眠与唤醒 | 阻塞、通知、定时唤醒和延迟采样能区分，不把采样间隔当纯切换代价。 | PASS | PASS | PASS | PASS | **PASS** | [H01](HOST.md#h01) · [H59](HOST.md#h59) · [说明](../LATENCY.md) · 实板 `compact` / `latency` |
| <a id="f05"></a>**F05** 周期与截止 | 检查周期发布、完成和故意不完成作业的截止事件。 | PASS | PASS | PASS | PASS | **PASS** | [H55](HOST.md#h55) · [H60](HOST.md#h60) · [H62](HOST.md#h62) · [H63](HOST.md#h63) · [realtime](TEMPLATES.md#realtime) · [partition](TEMPLATES.md#partition) · [说明](../JOB_TRACE.md) · 实板 `realtime` / `jobs` / `partition` |
| <a id="f06"></a>**F06** 应用生命周期 | 暂停保留现场、恢复继续、重启重建并推进代数，监督者在运行。 | PASS | PASS | PASS | PASS | **PASS** | [H07](HOST.md#h07) · [H01](HOST.md#h01) · [说明](../PROTECTED.md) · 实板 `lifecycle` / `recovery` |
| <a id="f07"></a>**F07** 静态资源 | 构建前核对资源表和限制，链接后复查实际区域、栈和静态容量。 | PASS | PASS | PASS | PASS | **PASS** | [H31](HOST.md#h31) · [H48](HOST.md#h48) · [H01](HOST.md#h01) · [components](TEMPLATES.md#components) · [protected_memory](TEMPLATES.md#protected_memory) · 实板 `memory` |
| <a id="f08"></a>**F08** Standard 有界动态资源 | 仅用配置预留额度，验证动态线程就绪项和 C / Rust 动态示例。无跨应用堆保证。 | PASS | N/A | N/A | N/A | **PASS** | [H01](HOST.md#h01) · [H58](HOST.md#h58) · [dynamic](TEMPLATES.md#dynamic) · [rust_dynamic](TEMPLATES.md#rust_dynamic) · [说明](../READY_QUEUE.md) |
| <a id="f09"></a>**F09** 应用内块池 | 转移所有权，覆盖耗尽、等候、释放、退出和重启回收。 | PASS | PASS | PASS | PASS | **PASS** | [H52](HOST.md#h52) · [H22](HOST.md#h22) · [blocks](TEMPLATES.md#blocks) · [说明](../BLOCKS.md) · 实板 `blocks` |

## IPC 和应用连接

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="f10"></a>**F10** 互斥锁与继承 | 竞争、继承传播、移交、持有者故障和超时有界处理。 | PASS | PASS | PASS | PASS | **PASS** | [H01](HOST.md#h01) · [H15](HOST.md#h15) · [ipc](TEMPLATES.md#ipc) · [说明](../IPC_VERIFICATION.md) · 实板 `lock_recovery` |
| <a id="f11"></a>**F11** 信号量、通知和队列 | 构建不同 IPC 组合并检查状态、等待、唤醒、超时和满队列处理。 | PASS | PASS | PASS | PASS | **PASS** | [H50](HOST.md#h50) · [H01](HOST.md#h01) · [ipc](TEMPLATES.md#ipc) · [说明](../IPC_VERIFICATION.md) · 实板 `core` |
| <a id="f12"></a>**F12** 事件与等待集合 | 校验位掩码、事件传播、声明顺序、无等待集合裁剪和跨域拒绝。 | PASS | PASS | PASS | PASS | **PASS** | [H53](HOST.md#h53) · [events](TEMPLATES.md#events) · [说明](../EVENTS.md) · 实板 `events` |
| <a id="f13"></a>**F13** Stream 与消息 | 字节环、跨界、短读和带长度消息按声明处理。 | PASS | PASS | PASS | PASS | **PASS** | [H51](HOST.md#h51) · [H49](HOST.md#h49) · [frames](TEMPLATES.md#frames) · 实板 `frames` |
| <a id="f14"></a>**F14** 应用端口、直连与总线 | 局部端口号由配置路由。检查订阅分发、拥塞、状态过期和请求应答。 | PASS | PASS | PASS | PASS | **PASS** | [H17](HOST.md#h17) · [H01](HOST.md#h01) · [bus](TEMPLATES.md#bus) · [说明](../RECORD_PORTS.md) · 实板 `access` / `records` |
| <a id="f15"></a>**F15** 定长结构体互通 | C 与 Rust 按相同宽度和版本传递 Queue / State，检查不一致声明、表偏移、序号与代数。 | PASS | PASS | PASS | PASS | **PASS** | [H20](HOST.md#h20) · [H22](HOST.md#h22) · [protected_records](TEMPLATES.md#protected_records) · [应用专项](../../tests/acceptance/validation/applications.json) · [说明](../RECORD_PORTS.md) · 实板 `records` |
| <a id="f16"></a>**F16** 单写多读 | 以内核持有的槽和受检复制实现已配置读者的一致快照。发布结果按目的端检查。 | PASS | PASS | PASS | PASS | **PASS** | [H01](HOST.md#h01) · [H20](HOST.md#h20) · [protected_records](TEMPLATES.md#protected_records) · [说明](../RECORD_PORTS.md) · 实板 `records` |
| <a id="f17"></a>**F17** 跨应用裸共享指针 | 当前接口不提供跨域任意可写映射。应用内块池不得当作跨域零拷贝。 | N/A | N/A | N/A | N/A | **N/A** | [说明](../RECORD_PORTS.md) |

## 片内外设和驱动

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="f18"></a>**F18** 授权和资源推导 | 核对控制器、端点、实例、独占权、时钟、引脚及链接表。 | PASS | PASS | PASS | PASS | **PASS** | [H45](HOST.md#h45) · [H26](HOST.md#h26) · [说明](../DEVICE_PERMISSIONS.md) · 实板 `device` |
| <a id="f19"></a>**F19** 社区驱动包 | 按清单推导权限，支持应用内和独立应用接入。拒绝内容变化、权限冲突和不兼容接口。 | PASS | N/A | N/A | N/A | **PASS** | [H29](HOST.md#h29) · [H44](HOST.md#h44) · [driver](TEMPLATES.md#driver) · [说明](../DRIVER_PACKAGES.md) |
| <a id="f20"></a>**F20** GPIO 与片上路由 | 静态引脚冲突、保留调试资源和权限检查，未驱动实际外部负载。 | PASS | N/A | N/A | N/A | **PASS** | [H45](HOST.md#h45) · [H17](HOST.md#h17) · [minimal_led](TEMPLATES.md#minimal_led) · [说明](../CONFIGURATION.md) |
| <a id="f21"></a>**F21** 连续 SPI 与组合 I²C | 检查多字节、片选、重复起始、长度、轮询、错误和取消状态，模板只做目标构建。 | PASS | N/A | N/A | N/A | **PASS** | [H01](HOST.md#h01) · [H26](HOST.md#h26) · [H29](HOST.md#h29) · [stepped_io](TEMPLATES.md#stepped_io) · [说明](../STEPPED_IO.md) |
| <a id="f22"></a>**F22** SPI / I²C 外部事务 | 当前制品未接已知从机及逻辑分析仪，片选时序、ACK、读回及总线忙恢复待测。 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | **UNKNOWN** | [说明](../STEPPED_IO.md) |
| <a id="f23"></a>**F23** UART 事务 | 检查中断接收配置、空接收、分步发送、队列边界和超时。无引脚工况未测外部收发。 | PASS | PASS | PASS | PASS | **PASS** | [H19](HOST.md#h19) · [H25](HOST.md#h25) · [说明](../STEPPED_IO.md) · 实板 `stepped` / `io_trace` |
| <a id="f24"></a>**F24** USART2 TX DMA | 控制器完成、超时、取消、重用及缓存处理符合配置。 | PASS | PASS | PASS | PASS | **PASS** | [H01](HOST.md#h01) · [H38](HOST.md#h38) · [dma](../../tests/acceptance/validation/dma_model.json) · [说明](../DMA_MODEL.md) · 实板 `dma` / `dma_recovery` |
| <a id="f25"></a>**F25** 内部模拟量 | 内部通道转换与授权、计时和超时，未作幅值校准。 | PASS | PASS | PASS | PASS | **PASS** | [H43](HOST.md#h43) · [H27](HOST.md#h27) · [说明](../ANALOG.md) · 实板 `adc` / `adc_window` / `adc_trace` |
| <a id="f26"></a>**F26** 定时器 | 内部计数、控制、独占、对端进展和错误参数。未测输出波形。 | PASS | PASS | PASS | PASS | **PASS** | [H46](HOST.md#h46) · [说明](../TIMER_CONTROL.md) · 实板 `timer` |
| <a id="f27"></a>**F27** FDCAN 内部回环 | G474 与 H743 内部发送及接收有进展。F407 为 bxCAN，不适用。 | N/A | N/A | PASS | PASS | **PASS** | 实板 `fdcan` |
| <a id="f28"></a>**F28** 外部串口与 CAN | 当前工况未建立外接对端。以往串口发送未收到预期帧，见已知问题。 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | **UNKNOWN** | [说明](../KNOWN_ISSUES.md) |
| <a id="f29"></a>**F29** SD 只读路径 | 检查控制器独占、读块范围、链接表和仿真拒绝。未接卡。 | PASS | N/A | N/A | N/A | **PASS** | [H47](HOST.md#h47) · [sd_read](TEMPLATES.md#sd_read) · [sd_fat](TEMPLATES.md#sd_fat) · [说明](../SD_READ.md) |
| <a id="f30"></a>**F30** 外接 SD 卡 | 需要实卡、接线和可核对内容的介质。当前验收不包含写卡。 | UNKNOWN | UNKNOWN | N/A | UNKNOWN | **UNKNOWN** | [说明](../SD_READ.md) |

## 服务和开发界面

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="f31"></a>**F31** 可选服务 | 按需链接工作、日志、软件看门狗、参数与命令接口，验证命令交互和服务组合。 | PASS | PASS | PASS | PASS | **PASS** | [H54](HOST.md#h54) · [H18](HOST.md#h18) · [services](TEMPLATES.md#services) · [说明](../SERVICE_GUIDE.md) · 实板 `services` |
| <a id="f32"></a>**F32** Shell 与调试 | C、Rust 控制台和六应用示例用 QEMU 串口逐条核对应答，主机检查编辑、溢出及重新同步。 | PASS | N/A | N/A | N/A | **PASS** | [H19](HOST.md#h19) · [shell](TEMPLATES.md#shell) · [rust_console](TEMPLATES.md#rust_console) · [comprehensive](TEMPLATES.md#comprehensive) · [应用专项](../../tests/acceptance/validation/applications.json) · [说明](../SERVICE_GUIDE.md) |
| <a id="f33"></a>**F33** 应用控制与授权 | 内存命令可按授权暂停、恢复、启停目标，未授权操作拒绝。 | PASS | PASS | PASS | PASS | **PASS** | [H18](HOST.md#h18) · [services](TEMPLATES.md#services) · [应用专项](../../tests/acceptance/validation/applications.json) · [说明](../SERVICE_GUIDE.md) · 实板 `services` |
| <a id="f34"></a>**F34** 在线观察 | 只读线程、允许查看的故障和执行计数。拒绝撕裂、过期和与 Flash 不匹配的样本。 | PASS | PASS | PASS | PASS | **PASS** | [H61](HOST.md#h61) · [observer](TEMPLATES.md#observer) · [说明](../INSPECTION.md) · 实板 `observer` |
| <a id="f35"></a>**F35** 文件、网络与升级子集 | 内存 FAT16、IPv4/UDP 回环、候选镜像校验和同时运行的闭环。 | PASS | PASS | PASS | PASS | **PASS** | [H33](HOST.md#h33) · [telemetry](TEMPLATES.md#telemetry) · [firmware_check](TEMPLATES.md#firmware_check) · [说明](../SERVICES.md) · 实板 `telemetry` / `firmware_check` / `service_load` |
| <a id="f36"></a>**F36** 未实现的产品功能 | 未提供完整外网服务、掉电安全的写入切换和引导回滚。不能依赖候选校验器完成升级。 | N/A | N/A | N/A | N/A | **N/A** | [说明](../KNOWN_ISSUES.md) |
| <a id="f37"></a>**F37** 统一 CLI | 同一工程的校验、构建、仿真、核对、烧录计划与实际模式一致，旧命令不再决定成熟度。 | PASS | N/A | N/A | N/A | **PASS** | [H16](HOST.md#h16) · [H31](HOST.md#h31) · [说明](../VERIFICATION.md) |
| <a id="f38"></a>**F38** SSStudio | 浏览器中的页面、语言、蓝色深浅主题、配置回写和诊断，以及原生 WebView2 自检。 | PASS | N/A | N/A | N/A | **PASS** | [H17](HOST.md#h17) · [编辑器实测](../../tests/acceptance/validation/editor.json) · [说明](../WINDOWS.md) |
| <a id="f39"></a>**F39** VS Code | 隔离安装、受限模式、命令注册、悬停、补全、在线诊断、编辑器和烧录预览。 | PASS | N/A | N/A | N/A | **PASS** | [H17](HOST.md#h17) · [编辑器实测](../../tests/acceptance/validation/editor.json) · [说明](../WINDOWS.md) |
| <a id="f40"></a>**F40** IOC 与 SVD | 检查导入、保留中断、DMA 配置、器件不符、迁移预览和重复导入。范围限已支持字段。 | PASS | N/A | N/A | N/A | **PASS** | [H17](HOST.md#h17) · [H05](HOST.md#h05) · [说明](../CONFIGURATION.md) |
| <a id="f41"></a>**F41** 开发教程和模板 | 按教程源码创建线程。39 个目标模板、35 个仿真镜像、4 次按预期拒绝和 25 个可选芯片组合。 | PASS | N/A | N/A | N/A | **PASS** | [H23](HOST.md#h23) · [H39](HOST.md#h39) · [H21](HOST.md#h21) · [H40](HOST.md#h40) · [说明](../APPLICATION_DEVELOPMENT.md) |
| <a id="f42"></a>**F42** C / Rust 混合 | 编译、独立链接、调用、借用与析构约束，固定消息在真实分区间往返。 | PASS | PASS | PASS | PASS | **PASS** | [H22](HOST.md#h22) · [H20](HOST.md#h20) · [mixed](TEMPLATES.md#mixed) · [c_app](TEMPLATES.md#c_app) · [rust_app](TEMPLATES.md#rust_app) · [protected_records](TEMPLATES.md#protected_records) · [应用专项](../../tests/acceptance/validation/applications.json) · [说明](../API.md) · 实板 `records` |

## 制品、复现和移植

| 编号与项目 | 判据或缺口 | 主机 | [F407](F407.md) | [G474](G474.md) | [H743](H743.md) | 结论 | 依据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| <a id="f43"></a>**F43** 裁剪与用量 | 比较定时器、服务、IPC、采样与驱动移除后的目标镜像，以及 Flash 和 RAM 布局。 | PASS | N/A | N/A | N/A | **PASS** | [H59](HOST.md#h59) · [H46](HOST.md#h46) · [H50](HOST.md#h50) · [H60](HOST.md#h60) · [H54](HOST.md#h54) · [H29](HOST.md#h29) · [说明](../FOOTPRINT.md) |
| <a id="f44"></a>**F44** 原始命令摘要相同 | 在新目录重建 8 个工程，原始命令文件都包含新根目录，严格逐字节等同条件未满足。 | FAIL | N/A | N/A | N/A | **FAIL** | [原摘要差异](../../tests/acceptance/validation/commands.json) |
| <a id="f45"></a>**F45** 可复现固件 | 同工具链、独立目录和相同配置重建 8 份，核对所有 ELF、输入、资源与参数。只允许 SDK 和工程根目录迁移。 | PASS | N/A | N/A | N/A | **PASS** | [八项换根](../../tests/acceptance/validation/rebuild.json) |
| <a id="f46"></a>**F46** 内核与移植源码 | 检查依赖方向、能力表、类型、汇编 ABI、SVC 和定时器。覆盖两类 Thumb 目标和三个 P0 的 Standard / Protected。 | PASS | N/A | N/A | N/A | **PASS** | [H03](HOST.md#h03) · [H04](HOST.md#h04) · [H02](HOST.md#h02) · [静态移植](../../tests/acceptance/validation/check-port-sources.json) · [说明](../PORT_STATIC.md) |
| <a id="f47"></a>**F47** M3 适配 | F103C8 Standard 交叉构建、CPU 代理启动、自检与拒绝不支持的 Protected。无 F103 实板数据。 | PASS | N/A | N/A | N/A | **PASS** | [H05](HOST.md#h05) · [H04](HOST.md#h04) · [H43](HOST.md#h43) · [f103](TEMPLATES.md#f103) · [f103_adc](TEMPLATES.md#f103_adc) · [说明](../F103.md) |
| <a id="f48"></a>**F48** 开发者移植入口 | 运行最小模板、检查能力、SVD 和受影响组件。新平台须自行验证硬件条件。 | PASS | N/A | N/A | N/A | **PASS** | [H05](HOST.md#h05) · [H24](HOST.md#h24) · [说明](../PORTING.md) |
| <a id="f49"></a>**F49** 其他 CPU 与实板 | 本轮不新增非 P0 / P1 平台工作。F103 板卡、其他 Cortex-M、Cortex-R 和 RISC-V 实板均在范围外。 | N/A | N/A | N/A | N/A | **N/A** | [说明](../PORTING.md) |

[功能矩阵](FUNCTIONS.md) · [保护矩阵](PROTECTION.md) · [复现方法](../../tests/acceptance/README.md)
