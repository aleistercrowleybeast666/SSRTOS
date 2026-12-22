# SSRTOS 分范围验收

[开发入口](../README.md) · [工程报告](ENGINEERING.md) · [双向追踪](TRACEABILITY.md) · [验收操作](../../tests/acceptance/README.md) · [当前检查索引](../../tests/acceptance/validation/current.json) · [原始矩阵](README.md)

从 `7505178dc755` 开始。下表覆盖旧版 94 项和新增契约。冻结清单中 57 个内核、IPC、上下文、MPU 与 Lean 输入已逐文件比对。
冻结比对只允许平台选择中断向量序号，异常和切换指令逐字节核对。当前列只认下表明确列出的范围。旧结论用于定位，不自动转给新固件。改动证据所依赖的输入后须重新检查，缺证记 UNKNOWN。已验证子集不能外推到其他配置。

| 范围 | PASS | FAIL | UNKNOWN | N/A | 用途 |
| --- | ---: | ---: | ---: | ---: | --- |
| [A OS 功能](#a) | 51 | 0 | 3 | 3 | 按声明的平台、模式和可选能力检查驱动功能。仅明确声明外部通信或实卡时才要求实际对端或介质。 |
| [B OS 自身保护](#b) | 42 | 0 | 0 | 2 | Protected 在 A 之外还需满足对应的隔离与恢复契约。必要能力缺失必须明确拒绝。 |
| [C 性能、时序与稳定性](#c) | 6 | 0 | 4 | 0 | 只有在工程声明相关指标时才按其约定验收。采样、估计、条件上界和严格上界分开。 |
| [D 工程质量、复用及可复现性](#d) | 11 | 0 | 1 | 0 | 按声明检查质量、工程评估和复用资料。Protected 现有配置证明与静态、增量和制品检查由 B 强制执行。 |
| [E 部署与整机](#e) | 0 | 0 | 0 | 5 | 产品团队负责设备、环境、应用、整机和认证。这里不对具体产品判为通过。 |

常规版本满足所声明的 A 项，Protected 还必须满足相应的 B 项。对所选范围，任何 FAIL 均失败，必要项 UNKNOWN 不能通过。N/A 不计为通过，不按总分放行。

严格数学证明和完整处理器建模只列在[研究附录](#research)，不进入 A–E 的计数或普通版本判定。具体承诺的时限和隔离条件仍须核对，缺少足以支撑该承诺的证据时不能宣称通过。现有 Lean 配置回归属于 B35。

F44 的原始命令逐字节等同比较退役。D01 沿用 F45 的根目录替换，保留参数与链接顺序、输入与制品摘要。P13 逐设备列出义务。P24、P25 的机制见 B15–B23，测量见 C，严格证明另列。P33、P41、P43 与独立签审不作为普通构建条件。P44 的基础检查、独立审核和认证分列。

### 明确声明的检查范围

用 `scope.py --assess Standard` 核对本页所列的公共参考功能，Protected 在此基础上增加保护项。只核对列出的证据，不能代替审核具体产品配置。附加能力和承诺用 `--include` 逐项列出，例如 `--assess Protected --include A24 C12` 会同时检查 DMA 所有权和撤销，以及所承诺的时间条件。
片内接口按[外设功能和恢复契约](DEVICE_RECOVERY.md)验收。引脚电平、波形、模拟精度和外部负载安全归 E02。A22c、A28、A30 仅用于额外声明实物通信或真实介质，不能用回环、寄存器模型或其他实例代替。不声明这些链路时无需接设备。

A24 的 Protected 实板证据以 D-cache 关闭为限。H743 启用 D-cache 后还须声明 B49，不能从共用驱动的 B11 直接推导。

- 公共参考功能 A01 A02 A03 A04 A05 A06 A07 A09 A10 A11 A12 A13 A14 A15 A16 A18 A33 A34 A37 A42 A43 A50 A51
- Protected 追加 B01 B02 B03 B04 B05 B06 B08 B09 B15 B16 B17 B18 B19 B20 B22 B23 B27 B28 B29 B30 B31 B32 B34 B35 B37 B38 B39 B46 B47
- 仅在 Standard 有对应参考记录或接口 A08 A22a A22b A29 A30 A47 A56 A58 C08 C10 C13
- 仅在 Protected 有对应参考记录或接口 A52 C01
- Protected 勾选设备或服务时追加 A20 → B13f，A21 → B12 B13b B21，A22c → B12 B13b B21，A23 → B13c，A24 → B10 B11 B13a，A25 → B13d B21，A26 → B13e，A27 → B13g，A28 → B13c B13g，A52 → A53 A54 B48，A53 → B48，A54 → B48，B49 → A24 B10 B11 B13a

## 当前适用证据

- <a id="run-cross-root"></a>[cross-root](../../tests/acceptance/validation/device-host.json) · PASS · G474 Standard 定时器 26 条、F407 Protected 预算工程 31 条编译命令。迁移到中文空格目录，规范化命令、ELF、HEX、BIN 一致。两者额外引入头文件均触发 SS454。
- <a id="run-multiboard"></a>[multiboard](../../tests/acceptance/validation/multiboard.json) · PASS · 三板共同的 Protected 生产者和所有者应用。核对授权通信、异步读写、日志、独立故障记录、二进制数据和满载计数。
- <a id="run-oled"></a>[oled](../../tests/acceptance/validation/display_demo.json) · PASS · F407 标准模式，I²C2 PB10/PB11，0x3C。1,060 个字节应答，结束时发送关屏命令。无人工视觉确认。
- <a id="run-nor-read"></a>[nor-read](../../tests/acceptance/validation/storage_demo.json) · PASS · H743 标准模式，板载 QUADSPI 间接单线读取，EF4017、SFDP、8 MiB 容量和样本读回。
- <a id="run-nor-scratch"></a>[nor-scratch](../../tests/acceptance/validation/nor-scratch.json) · PASS · H743 已授权空白区 0x7000，写入 16 字节，换只读镜像确认，再擦除一个扇区并读回。未做断电复验。
- <a id="run-measure"></a>[measure](../../tests/acceptance/validation/cycles.json) · PASS · 三板 HSI，同负载的固件、资源、周期、IRQ、系统调用、分区及服务开销。调度结论仅在明示假设下成立。
- <a id="run-time-claim"></a>[time-claim](../../tests/acceptance/validation/cycles.json) · UNKNOWN · 示例 4 ms 目标只能在输入假设下推导。最低频率、开销和干扰上界在具体板卡上未充分确认。
- <a id="run-adc-open"></a>[adc-open](../../tests/acceptance/validation/adc-incidents.json) · UNKNOWN · F407 停核快照有进展，不停核读取仍有拒收记录。历史 ADC 观察异常保持开放。
- <a id="run-nor-littlefs"></a>[nor-littlefs](../../tests/acceptance/validation/nor-littlefs.json) · PASS · H743 Standard，限定空白区 0x6000–0x7FFF。13 次编程后实际换只读固件，重挂载读回 8 字节。逐字节确认后两次扇区擦除，末次独立读回为空。
- <a id="run-ram-files"></a>[ram-files](../../tests/acceptance/validation/media.json) · PASS · FatFs 块设备和 littlefs NOR 均使用 RAM 介质。QEMU 和 F407 跑相同请求，覆盖错误、超时、队列满和日志背压。真实 TF 卡无记录。
- <a id="run-protected-elf"></a>[protected-elf](../../tests/acceptance/validation/objects-device.json) · PASS · 55 份 Protected 最终镜像。检查 O0、LTO 关闭、Lean 命令、静态向量、预算 IRQ、特权指令位置、选定汇编路径、ABI 和应用摘要。315 次反例检查。
- <a id="run-shell-apps"></a>[shell-apps](../../tests/acceptance/validation/applications-current.json) · PASS · 实际链接的 C Shell、Rust 控制台和多应用组合。QEMU 逐项核对 51、54 和 40 个请求。另核查记录端口布局及拒绝被更改的制品。
- <a id="run-review"></a>[review](../../tests/acceptance/validation/review-device.json) · PASS · 核心、平台和 SDK 复杂度以及 unsafe 和汇编复核清单。保留超限点用于变更评审，不按单一阈值判退。
- <a id="run-coverage"></a>[coverage](../../tests/acceptance/validation/coverage-current.json) · PASS · 主机 9 个 C 插桩配置的范围、未覆盖行和 MC/DC 缺口，内核 Rust 检查条件方向。
- <a id="run-independent"></a>[independent](../../tests/acceptance/validation/review-device.json) · UNKNOWN · Rust 条件方向、抽样审核和部分 C 主机覆盖没有给出全系统 MC/DC、独立签审或工具资格。
- <a id="run-functional"></a>[functional](../../tests/acceptance/validation/device-host.json) · PASS · Rust 工作区测试、模板及 IPC 仿真。调度、静态与 Standard 动态额度、消息、块池、应用控制和受检复制按具体配置验证。
- <a id="run-reference"></a>[reference](../../tests/acceptance/validation/device-builds.json) · PASS · 137 个主表配置和两份 H743 缓存配置重建。125 个制品相同，14 个按新实测判定。主表原 104 项中的两个 M4 compact 仍按相同制品复用。
- <a id="run-device"></a>[device](../../tests/acceptance/validation/device-host.json) · PASS · 授权、IRQ 路由、步进事务、撤销与队列边界。SD 限于只读路径构建及拒绝逻辑。GPIO 授权和寄存器写使用主机替身。
- <a id="run-peripherals"></a>[peripherals](../../tests/acceptance/validation/board-changes.json) · PASS · 原制品仍相同的 USART2 TX DMA、片内单次 ADC、G474/H743 FDCAN 回环。控制器改版的定时器和 ADC 窗口另查新实测。
- <a id="run-local-cleanup"></a>[local-cleanup](../../tests/acceptance/validation/device-host.json) · PASS · SPI/I²C 在复位或释放未确认时保留占用。串口 RX 以停止确认后清 FIFO 为界。单次 ADC 撤销应用归属，旧转换排空前不重新分配。主机故障替身和状态机检查。
- <a id="run-faults"></a>[faults](../../tests/acceptance/validation/guard-core.json) · PASS · 三板 Protected 的 memory、records、dma_recovery、lock_trace。检查异常、跨应用隔离、代数、锁移交、TX DMA 暂停继续与故障撤销。物理末位和未支持总线不在范围内。
- <a id="run-guard-io"></a>[guard-io](../../tests/acceptance/validation/device-reruns.json) · PASS · 三板内部 ADC 超时与回绕、F407 片内串口和 SPI 分步传输按新镜像实测。G474、H743 内部串口的原 guard-io 镜像相同。核查进展和 512 段结算。
- <a id="run-adc-halted"></a>[adc-halted](../../tests/acceptance/validation/device-reruns.json) · PASS · F407 内部 ADC 转换、超时和窗口。新镜像停核快照分别推进 16、17、16 轮。拒收未提交和不停核异常，见 C09。
- <a id="run-clocks-m4"></a>[clocks-m4](../../tests/acceptance/validation/clock-m4.json) · PASS · F407 和 G474 HSI、PLL 的核心和预算工况，每组预算核对 512 段。定时器用例按新实测单列。
- <a id="run-clocks-m7"></a>[clocks-m7](../../tests/acceptance/validation/clock-m7.json) · PASS · H743 HSI 与 PLL 真机读回及两组各 512 段预算。TIM1 新版改用重烧记录。
- <a id="run-mandatory"></a>[mandatory](../../tests/acceptance/validation/device-host.json) · PASS · 强制资源、MPU、设备授权、窗口、预算、故障、移植能力、构建参数及增量复用的正反例。缺少必要能力时拒绝。
- <a id="run-models"></a>[models](../../tests/acceptance/validation/device-host.json) · PASS · Lean 构建及主机差分。日历 4,992、计费 3,627、DMA 4,399、RAM 12,674 行，含拒绝用例。范围只到具体模型与被调用的软件路径。
- <a id="run-platform"></a>[platform](../../tests/acceptance/validation/device-host.json) · PASS · Cortex-M 移植的类型、依赖、ABI 和链接。F103C8 仅 Standard 交叉构建与 CPU 代理启动，未做板级验收。STM32 静态时钟、冲突及 HAL/LL 白名单按用例检查。
- <a id="run-development"></a>[development](../../tests/acceptance/validation/device-host.json) · PASS · 检查 CLI、IOC 再导入、真实文件编辑、6 组工作台流程、构建错误定位、42 个 STM32 工程、37 个仿真和 31 个入门组合。
- <a id="run-service-policy"></a>[service-policy](../../tests/acceptance/validation/device-host.json) · PASS · 主机与仿真核查混合实时性类别、单一设备所有者、满队列、超时、过期及权限。只有配置显式选用的库才参与链接。
- <a id="run-installed"></a>[installed](../../tests/acceptance/validation/editor-current.json) · PASS · 原工程包的界面见证。中文与空格路径、5 个 Standard 工程和 Protected 保护用例，WebView2 自检和隔离 VS Code 的 23 个命令。只对未变界面复用。当前 CLI 和工程包另按实际制品核查。
- <a id="run-basic"></a>[basic](../../tests/acceptance/validation/device-host.json) · PASS · 工作区 Rust 测试和 Clippy 全功能检查以及跨目标类型与汇编复核。排版单独保留实际结果。
- <a id="run-toolchain"></a>[toolchain](../../tests/acceptance/validation/tools-current.json) · PASS · 17 个开发工具的版本与摘要快照，复核各制品编译器和链接工具身份。旧主机程序摘要只对应原修订。实际交付程序取自各自 SDK 清单。
- <a id="run-partial-time"></a>[partial-time](../../tests/acceptance/validation/cycles.json) · UNKNOWN · 有条件的切换、IPC、预算、窗口和调度样本。缺少外部中断事件到处理入口、所有不可抢占区间与最低供应的完整覆盖。
- <a id="run-endurance"></a>[endurance](../../tests/performance/results/soak-gaps.json) · UNKNOWN · H743 历史计数回退根因未确定。不同 ELF、观察中断与短测不能拼接为长时连续性。
- <a id="run-short"></a>[short](../../tests/acceptance/validation/continuity.json) · PASS · 三板 Standard 同一制品各 6 对连续进展快照，分别持续 1,814、1,811、1,805 秒。保留 F407 首次使用历史比例的失败。
- <a id="run-cache-pair"></a>[cache-pair](../../tests/acceptance/validation/icache.json) · PASS · H743 Standard HSI 64 MHz，四应用五线程，D-cache 始终关闭。I-cache 开关各采 14 项、每项 32 个计数。另行暂停匹配计数表、制品和 CCR。
- <a id="run-account-replay"></a>[account-replay](../../tests/acceptance/validation/accounts-device.json) · PASS · Lean 4.19.0 核对 15 组有限实测，7,680 个区间、2,680 个片段。新跑 4 组 770 个片段并拒绝 15 个反例。其余 11 组按相同轨迹、投影、ELF、证明文本和检查库复用。没有机器码或未来时限结论。
- <a id="run-trace-links"></a>[trace-links](../../tests/acceptance/engineering.py) · PASS · 历史映射、设计与实现、93 条实际命令和 142 个实板配置。按需查询证据和受影响范围。
- <a id="run-defect-history"></a>[defect-history](../../docs/acceptance/ENGINEERING.md) · PASS · 按工况保留拒收、失败与后续复读。检查状态、受影响范围、原因或待查项与重测入口。有记录不代表问题已经解决。
- <a id="run-reuse"></a>[reuse](../../docs/acceptance/ENGINEERING.md) · PASS · 按内核、CPU、MCU、驱动划分复用条件及重验触发点。明确声明、第三方职责、配置与制品核查、未支持功能和假设。
- <a id="run-research"></a>[research](../../docs/acceptance/ENGINEERING.md) · UNKNOWN · 严格硬件界、完整处理器和总线干扰模型、端到端机器码细化未取得。G474 保留 HSI / PLL 的输入、实测及缺失参数，仅供可选研究。
- <a id="run-adc-pair"></a>[adc-pair](../../tests/acceptance/validation/adc-readback.json) · UNKNOWN · 原镜像 F407 ADC 同一镜像的 64 次补充读取。暂停时四个观察点各八份一致。在线 500 和 2,000 kHz、16 和 32 位均有组拒收，未确定根因。
- <a id="run-kit-retest"></a>[kit-retest](../../tests/acceptance/validation/desktop-retest.json) · PASS · 历史桌面包 ddd7eb0 的 1,572 个文件及全新工程检查。这里只核对该修订和发布记录的关联，当前 ZIP 另以解压后的 manifest.json 和随附校验文件为准。
- <a id="run-h743-dma"></a>[h743-dma](../../tests/acceptance/validation/h743-dma.json) · PASS · H743 开启 I-cache 和 D-cache，Protected 独占 USART2 TX，DMA1 Stream 0。两次记录验证在途故障撤销、回执清理和第 4 代连续复用。不含 RX 和其他通道。
- <a id="run-device-clocks"></a>[device-clocks](../../tests/acceptance/validation/device-reruns.json) · PASS · 三板内部定时器在 HSI 和 PLL 下均推进。所有 12 份含比较器的定时器和 ADC 程序，以及两份 F407 分步通信镜像均已重烧、读回和解码。
- <a id="run-device-recovery"></a>[device-recovery](../../tests/acceptance/validation/controller-recovery.json) · PASS · 三板先复现旧帧和定时器状态跨代残留，再用同配置的修复镜像重试。内部定时器和静默回环只对独占设备清理。确认故障现场、暂停保留、停用、重启和第 4 代复用。
- <a id="run-device-retirement"></a>[device-retirement](../../tests/acceptance/validation/device-host.json) · PASS · 真实 ARM 驱动和应用管理入口在三种主机寄存器模型上检查同步 GPIO 授权、停止后不可调度、换代无额外写。定时器超时仍检查回环，失败不复用。
- <a id="run-device-style"></a>[device-style](../../tests/acceptance/validation/device-host.json) · PASS · 工作区 cargo fmt --all -- --check 实测通过，旧 9 项差异及原失败仍可回查。
- <a id="run-external-optional"></a>[external-optional](../../docs/acceptance/ENGINEERING.md) · UNKNOWN · 仅声明实物链路才需要对应设备。通用 SPI 与 I²C 组合事务缺可核对的数据对端，串口和 CAN 缺成功帧交换，未接实际 SD 卡。屏幕应答、NOR、内部回环和 RAM 介质的结果不得代替。
- <a id="run-adc-live"></a>[adc-live](../../tests/acceptance/validation/device-observations.json) · UNKNOWN · 新 F407 adc_window 镜像一次暂停落在第 549 轮提交中，另一次不停核读回 23 字中有 20 字相同。均以 SS721 拒收。功能停核观察另列。

### 已替代的阶段记录

- [m4-clocks](../../tests/acceptance/validation/clock-m4.json) · 原判定 PASS · 平台修正后，两份 PLL 定时器镜像各有一个字节变化，保留原记录。本轮另核其余 8 份同制品，并重刷两个定时器工况。
- [cached-dma](../../tests/acceptance/validation/guard-core.json) · 原判定 UNKNOWN · 原 Protected 三板用例关闭了 D-cache。本次新增独立 H743 开缓存制品、在途寄存器和复用观测，保留原用例范围。
- [m4-timer-checked](../../tests/acceptance/validation/clock-current.json) · 原判定 PASS · 原两份 PLL 镜像因增加独占控制器清理而改变，与 H743 同批重测。
- [remaining-io](../../tests/acceptance/validation/board-changes.json) · 原判定 UNKNOWN · 已复现旧帧和片内定时器状态残留，修复后分别复验。GPIO 的约定为换代不隐式写入，不承诺物理状态。
- [unknown-links](../../tests/acceptance/validation/board-changes.json) · 原判定 UNKNOWN · 电气波形、精度与负载归 E02。可选外部功能仍无独立对端和实卡的成功记录。
- [style](../../tests/acceptance/validation/style-current.json) · 原判定 FAIL · 旧格式失败保留。已应用核对过的候选补丁，复核当前源码和最终制品。

<a id="a"></a>
## A OS 功能

按声明的平台、模式和可选能力检查驱动功能。仅明确声明外部通信或实卡时才要求实际对端或介质。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="a01"></a>A01 | 启动与计时 | [F01 PASS](FUNCTIONS.md#f01) | **PASS** | [multiboard](#run-multiboard) · [functional](#run-functional) · [reference](#run-reference) |
| <a id="a02"></a>A02 | 抢占与上下文 | [F02 PASS](FUNCTIONS.md#f02) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a03"></a>A03 | 就绪队列和时间片 | [F03 PASS](FUNCTIONS.md#f03) | **PASS** | [functional](#run-functional) |
| <a id="a04"></a>A04 | 睡眠与唤醒 | [F04 PASS](FUNCTIONS.md#f04) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a05"></a>A05 | 周期与截止 | [F05 PASS](FUNCTIONS.md#f05) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a06"></a>A06 | 应用生命周期 | [F06 PASS](FUNCTIONS.md#f06) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a07"></a>A07 | 静态资源 | [F07 PASS](FUNCTIONS.md#f07) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a08"></a>A08 | Standard 有界动态资源 | [F08 PASS](FUNCTIONS.md#f08) | **PASS** | [functional](#run-functional) |
| <a id="a09"></a>A09 | 应用内块池 | [F09 PASS](FUNCTIONS.md#f09) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a10"></a>A10 | 互斥锁与继承 | [F10 PASS](FUNCTIONS.md#f10) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a11"></a>A11 | 信号量、通知和队列 | [F11 PASS](FUNCTIONS.md#f11) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a12"></a>A12 | 事件与等待集合 | [F12 PASS](FUNCTIONS.md#f12) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a13"></a>A13 | Stream 与消息 | [F13 PASS](FUNCTIONS.md#f13) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a14"></a>A14 | 应用端口、直连与总线 | [F14 PASS](FUNCTIONS.md#f14) | **PASS** | [multiboard](#run-multiboard) · [shell-apps](#run-shell-apps) · [functional](#run-functional) · [reference](#run-reference) |
| <a id="a15"></a>A15 | 定长结构体互通 | [F15 PASS](FUNCTIONS.md#f15) | **PASS** | [shell-apps](#run-shell-apps) · [functional](#run-functional) · [reference](#run-reference) |
| <a id="a16"></a>A16 | 单写多读 | [F16 PASS](FUNCTIONS.md#f16) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a17"></a>A17 | 跨应用裸共享指针 | [F17 N/A](FUNCTIONS.md#f17) | **N/A** | 范围外 |
| <a id="a18"></a>A18 | 授权和资源推导 | [F18 PASS](FUNCTIONS.md#f18) | **PASS** | [functional](#run-functional) · [reference](#run-reference) · [device](#run-device) |
| <a id="a19"></a>A19 | 社区驱动包 | [F19 PASS](FUNCTIONS.md#f19) | **PASS** | [device](#run-device) |
| <a id="a20"></a>A20 | GPIO 路由、端点授权及同步寄存器操作 | [F20 PASS](FUNCTIONS.md#f20) | **PASS** | [device](#run-device) · [device-retirement](#run-device-retirement) |
| <a id="a21"></a>A21 | SPI 连续事务和 I²C 组合事务的接口、控制器与异常处理 | [F21 PASS](FUNCTIONS.md#f21) | **PASS** | [device](#run-device) |
| <a id="a22a"></a>A22a | F407 I²C2 屏幕地址、指令与数据应答及总线释放 | [F22 UNKNOWN](FUNCTIONS.md#f22) | **PASS** | [oled](#run-oled) |
| <a id="a22b"></a>A22b | H743 板载 QUADSPI 间接单线访问、识别与读回 | [F22 UNKNOWN](FUNCTIONS.md#f22) | **PASS** | [nor-read](#run-nor-read) · [nor-scratch](#run-nor-scratch) |
| <a id="a22c"></a>A22c | 可选实物对端，通用 SPI 与 I²C 组合读写 | [F22 UNKNOWN](FUNCTIONS.md#f22) | **UNKNOWN** | [external-optional](#run-external-optional) |
| <a id="a23"></a>A23 | 片内 UART 发送完成、接收状态和授权处理 | [F23 PASS](FUNCTIONS.md#f23) | **PASS** | [device](#run-device) · [peripherals](#run-peripherals) · [guard-io](#run-guard-io) |
| <a id="a24"></a>A24 | USART2 TX DMA | [F24 PASS](FUNCTIONS.md#f24) | **PASS** | [device](#run-device) · [peripherals](#run-peripherals) |
| <a id="a25"></a>A25 | 片内 ADC 采样、超时及权限，不评价模拟精度 | [F25 PASS](FUNCTIONS.md#f25) | **PASS** | [device](#run-device) · [peripherals](#run-peripherals) · [guard-io](#run-guard-io) · [adc-halted](#run-adc-halted) |
| <a id="a26"></a>A26 | 片内定时器计数、比较、更新和控制接口 | [F26 PASS](FUNCTIONS.md#f26) | **PASS** | [device](#run-device) · [device-clocks](#run-device-clocks) · [device-recovery](#run-device-recovery) |
| <a id="a27"></a>A27 | bxCAN 和 FDCAN 静默内部回环 | [F27 PASS](FUNCTIONS.md#f27) | **PASS** | [peripherals](#run-peripherals) · [device-recovery](#run-device-recovery) |
| <a id="a28"></a>A28 | 可选实物对端，外部串口与 CAN 帧交换 | [F28 UNKNOWN](FUNCTIONS.md#f28) | **UNKNOWN** | [external-optional](#run-external-optional) |
| <a id="a29"></a>A29 | SD 只读路径的独占、块范围、链接与仿真拒绝，未接卡 | [F29 PASS](FUNCTIONS.md#f29) | **PASS** | [device](#run-device) |
| <a id="a30"></a>A30 | 可选实物介质，外接 SD 卡识别和只读访问 | [F30 UNKNOWN](FUNCTIONS.md#f30) | **UNKNOWN** | [external-optional](#run-external-optional) |
| <a id="a31"></a>A31 | 可选服务 | [F31 PASS](FUNCTIONS.md#f31) | **PASS** | [shell-apps](#run-shell-apps) · [functional](#run-functional) · [reference](#run-reference) |
| <a id="a32"></a>A32 | Shell 与调试 | [F32 PASS](FUNCTIONS.md#f32) | **PASS** | [shell-apps](#run-shell-apps) · [functional](#run-functional) |
| <a id="a33"></a>A33 | 应用控制与授权 | [F33 PASS](FUNCTIONS.md#f33) | **PASS** | [shell-apps](#run-shell-apps) · [functional](#run-functional) · [reference](#run-reference) |
| <a id="a34"></a>A34 | 在线观察 | [F34 PASS](FUNCTIONS.md#f34) | **PASS** | [shell-apps](#run-shell-apps) · [functional](#run-functional) · [reference](#run-reference) |
| <a id="a35"></a>A35 | 文件、网络与升级子集 | [F35 PASS](FUNCTIONS.md#f35) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a36"></a>A36 | 未实现的产品功能 | [F36 N/A](FUNCTIONS.md#f36) | **N/A** | 范围外 |
| <a id="a37"></a>A37 | 统一 CLI | [F37 PASS](FUNCTIONS.md#f37) | **PASS** | [development](#run-development) · [installed](#run-installed) |
| <a id="a38"></a>A38 | SSStudio | [F38 PASS](FUNCTIONS.md#f38) | **PASS** | [development](#run-development) · [installed](#run-installed) |
| <a id="a39"></a>A39 | VS Code | [F39 PASS](FUNCTIONS.md#f39) | **PASS** | [installed](#run-installed) |
| <a id="a40"></a>A40 | IOC 与 SVD | [F40 PASS](FUNCTIONS.md#f40) | **PASS** | [platform](#run-platform) · [development](#run-development) |
| <a id="a41"></a>A41 | 开发教程和模板 | [F41 PASS](FUNCTIONS.md#f41) | **PASS** | [development](#run-development) |
| <a id="a42"></a>A42 | C / Rust 混合 | [F42 PASS](FUNCTIONS.md#f42) | **PASS** | [shell-apps](#run-shell-apps) · [functional](#run-functional) · [reference](#run-reference) |
| <a id="a43"></a>A43 | 裁剪与用量 | [F43 PASS](FUNCTIONS.md#f43) | **PASS** | [functional](#run-functional) · [reference](#run-reference) |
| <a id="a47"></a>A47 | M3 适配 | [F47 PASS](FUNCTIONS.md#f47) | **PASS** | [platform](#run-platform) |
| <a id="a48"></a>A48 | 开发者移植入口 | [F48 PASS](FUNCTIONS.md#f48) | **PASS** | [platform](#run-platform) |
| <a id="a49"></a>A49 | 其他 CPU 与实板 | [F49 N/A](FUNCTIONS.md#f49) | **N/A** | 范围外 |
| <a id="a50"></a>A50 | 平台插件、能力发现与芯片差异诊断 | 新增 | **PASS** | [platform](#run-platform) · [development](#run-development) |
| <a id="a51"></a>A51 | 静态时钟树、定时器频率及启动读回 | 新增 | **PASS** | [clocks-m4](#run-clocks-m4) · [clocks-m7](#run-clocks-m7) · [platform](#run-platform) · [device-clocks](#run-device-clocks) |
| <a id="a52"></a>A52 | 同一应用源文件在三板配置间切换 | 新增 | **PASS** | [multiboard](#run-multiboard) |
| <a id="a53"></a>A53 | 异步存储请求、容量、超时与唯一所有者 | 新增 | **PASS** | [multiboard](#run-multiboard) · [ram-files](#run-ram-files) · [service-policy](#run-service-policy) |
| <a id="a54"></a>A54 | 日志、故障记录与实验数据的背压和独立容量 | 新增 | **PASS** | [multiboard](#run-multiboard) · [ram-files](#run-ram-files) · [service-policy](#run-service-policy) |
| <a id="a55"></a>A55 | IOC 再导入与人工修改冲突处理 | 新增 | **PASS** | [platform](#run-platform) · [development](#run-development) |
| <a id="a56"></a>A56 | 明确选择的 HAL / LL 组件与保留资源 | 新增 | **PASS** | [platform](#run-platform) |
| <a id="a57"></a>A57 | 实际文件编辑和构建诊断 | 新增 | **PASS** | [development](#run-development) · [installed](#run-installed) |
| <a id="a58"></a>A58 | H743 受控两扇区 littlefs 创建、复位后挂载和清理 | 新增 | **PASS** | [nor-littlefs](#run-nor-littlefs) |

<a id="b"></a>
## B OS 自身保护

Protected 在 A 之外还需满足对应的隔离与恢复契约。必要能力缺失必须明确拒绝。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="b01"></a>B01 | 内核与应用 | [P01 PASS](PROTECTION.md#p01) | **PASS** | [reference](#run-reference) · [faults](#run-faults) · [mandatory](#run-mandatory) |
| <a id="b02"></a>B02 | 应用之间 | [P02 PASS](PROTECTION.md#p02) | **PASS** | [reference](#run-reference) · [faults](#run-faults) · [mandatory](#run-mandatory) |
| <a id="b03"></a>B03 | 栈底和异常帧 | [P03 PASS](PROTECTION.md#p03) | **PASS** | [reference](#run-reference) · [faults](#run-faults) · [mandatory](#run-mandatory) |
| <a id="b04"></a>B04 | SVC 与访问权限 | [P04 PASS](PROTECTION.md#p04) | **PASS** | [protected-elf](#run-protected-elf) · [reference](#run-reference) · [device](#run-device) · [mandatory](#run-mandatory) |
| <a id="b05"></a>B05 | 寄存器访问 | [P05 PASS](PROTECTION.md#p05) | **PASS** | [reference](#run-reference) · [device](#run-device) · [mandatory](#run-mandatory) |
| <a id="b06"></a>B06 | IPC 和共享读者 | [P06 PASS](PROTECTION.md#p06) | **PASS** | [shell-apps](#run-shell-apps) · [reference](#run-reference) · [faults](#run-faults) · [mandatory](#run-mandatory) |
| <a id="b08"></a>B08 | 可信边界 | [P08 PASS](PROTECTION.md#p08) | **PASS** | [device](#run-device) · [mandatory](#run-mandatory) |
| <a id="b09"></a>B09 | 片内设备与 IRQ | [P09 PASS](PROTECTION.md#p09) | **PASS** | [protected-elf](#run-protected-elf) · [reference](#run-reference) · [device](#run-device) · [peripherals](#run-peripherals) · [mandatory](#run-mandatory) |
| <a id="b10"></a>B10 | TX DMA 所有权 | [P10 PASS](PROTECTION.md#p10) | **PASS** | [device](#run-device) · [peripherals](#run-peripherals) · [faults](#run-faults) · [mandatory](#run-mandatory) · [models](#run-models) |
| <a id="b11"></a>B11 | H743 公用 TX DMA 驱动的缓存行交接与清理 | [P11 PASS](PROTECTION.md#p11) | **PASS** | [peripherals](#run-peripherals) |
| <a id="b12"></a>B12 | 分步事务 | [P12 PASS](PROTECTION.md#p12) | **PASS** | [device](#run-device) · [guard-io](#run-guard-io) · [adc-halted](#run-adc-halted) · [mandatory](#run-mandatory) |
| <a id="b13a"></a>B13a | USART2 TX DMA 取消、排空、超时隔离与跨代复用 | [P13 UNKNOWN](PROTECTION.md#p13) | **PASS** | [faults](#run-faults) · [mandatory](#run-mandatory) |
| <a id="b13b"></a>B13b | SPI 和 I²C 分步事务取消、释放总线和重新授权 | [P13 UNKNOWN](PROTECTION.md#p13) | **PASS** | [local-cleanup](#run-local-cleanup) |
| <a id="b13c"></a>B13c | 串口收发、接收中断与旧缓冲清理 | [P13 UNKNOWN](PROTECTION.md#p13) | **PASS** | [local-cleanup](#run-local-cleanup) |
| <a id="b13d"></a>B13d | ADC 撤销归属、超时票据和旧转换排空，排空前禁止复用 | [P13 UNKNOWN](PROTECTION.md#p13) | **PASS** | [local-cleanup](#run-local-cleanup) |
| <a id="b13e"></a>B13e | 独占内部比较器的停用、事件清理与应用重启，禁用中断和输出 | [P13 UNKNOWN](PROTECTION.md#p13) | **PASS** | [device-recovery](#run-device-recovery) · [device-retirement](#run-device-retirement) |
| <a id="b13f"></a>B13f | 同步 GPIO 写、停止时取消调度资格，换代不隐式改写锁存 | [P13 UNKNOWN](PROTECTION.md#p13) | **PASS** | [device-retirement](#run-device-retirement) |
| <a id="b13g"></a>B13g | 独占 bxCAN 和 FDCAN 静默回环的停用、队列清理及换代 | [P13 UNKNOWN](PROTECTION.md#p13) | **PASS** | [device-recovery](#run-device-recovery) · [device-retirement](#run-device-retirement) |
| <a id="b13h"></a>B13h | SDIO、SDMMC1 与 QUADSPI 当前无 Protected 授权路径，启用时拒绝 SD 和 QSPI 后端 | [P13 UNKNOWN](PROTECTION.md#p13) | **N/A** | 范围外 |
| <a id="b15"></a>B15 | 预算硬件要求 | [P15 PASS](PROTECTION.md#p15) | **PASS** | [protected-elf](#run-protected-elf) · [clocks-m4](#run-clocks-m4) · [clocks-m7](#run-clocks-m7) · [mandatory](#run-mandatory) · [platform](#run-platform) |
| <a id="b16"></a>B16 | 线程与应用分账 | [P16 PASS](PROTECTION.md#p16) | **PASS** | [reference](#run-reference) · [clocks-m4](#run-clocks-m4) · [clocks-m7](#run-clocks-m7) · [mandatory](#run-mandatory) · [models](#run-models) |
| <a id="b17"></a>B17 | 超额处置 | [P17 PASS](PROTECTION.md#p17) | **PASS** | [reference](#run-reference) · [clocks-m4](#run-clocks-m4) · [clocks-m7](#run-clocks-m7) · [mandatory](#run-mandatory) |
| <a id="b18"></a>B18 | 固定窗与补充 | [P18 PASS](PROTECTION.md#p18) | **PASS** | [reference](#run-reference) · [clocks-m4](#run-clocks-m4) · [clocks-m7](#run-clocks-m7) · [mandatory](#run-mandatory) · [models](#run-models) |
| <a id="b19"></a>B19 | 时钟回绕 | [P19 PASS](PROTECTION.md#p19) | **PASS** | [mandatory](#run-mandatory) · [models](#run-models) |
| <a id="b20"></a>B20 | 静态时钟限制与计数可表示性 | [P20 PASS](PROTECTION.md#p20) | **PASS** | [clocks-m4](#run-clocks-m4) · [clocks-m7](#run-clocks-m7) · [mandatory](#run-mandatory) · [platform](#run-platform) |
| <a id="b21"></a>B21 | 分步外设与调度 | [P21 PASS](PROTECTION.md#p21) | **PASS** | [device](#run-device) · [guard-io](#run-guard-io) · [adc-halted](#run-adc-halted) · [mandatory](#run-mandatory) |
| <a id="b22"></a>B22 | 等待与容量 | [P22 PASS](PROTECTION.md#p22) | **PASS** | [faults](#run-faults) · [mandatory](#run-mandatory) |
| <a id="b23"></a>B23 | 算法工作量 | [P23 PASS](PROTECTION.md#p23) | **PASS** | [mandatory](#run-mandatory) · [models](#run-models) |
| <a id="b27"></a>B27 | 故障归属与保存 | [P27 PASS](PROTECTION.md#p27) | **PASS** | [reference](#run-reference) · [faults](#run-faults) · [mandatory](#run-mandatory) |
| <a id="b28"></a>B28 | 继续与重建 | [P28 PASS](PROTECTION.md#p28) | **PASS** | [reference](#run-reference) · [faults](#run-faults) · [mandatory](#run-mandatory) · [models](#run-models) |
| <a id="b29"></a>B29 | 重启风暴 | [P29 PASS](PROTECTION.md#p29) | **PASS** | [reference](#run-reference) · [mandatory](#run-mandatory) |
| <a id="b30"></a>B30 | 持锁故障和移交 | [P30 PASS](PROTECTION.md#p30) | **PASS** | [reference](#run-reference) · [faults](#run-faults) · [mandatory](#run-mandatory) |
| <a id="b31"></a>B31 | 在途故障与代数 | [P31 PASS](PROTECTION.md#p31) | **PASS** | [reference](#run-reference) · [faults](#run-faults) · [mandatory](#run-mandatory) · [models](#run-models) |
| <a id="b32"></a>B32 | 其他应用持续运行 | [P32 PASS](PROTECTION.md#p32) | **PASS** | [reference](#run-reference) · [faults](#run-faults) · [guard-io](#run-guard-io) · [mandatory](#run-mandatory) |
| <a id="b34"></a>B34 | 强制配置 | [P34 PASS](PROTECTION.md#p34) | **PASS** | [mandatory](#run-mandatory) |
| <a id="b35"></a>B35 | Protected 既有配置与 Lean 回归、O0、禁 LTO、影响分析及制品核查 | [P35 PASS](PROTECTION.md#p35) | **PASS** | [protected-elf](#run-protected-elf) · [shell-apps](#run-shell-apps) · [mandatory](#run-mandatory) · [models](#run-models) |
| <a id="b37"></a>B37 | 独立应用与影响 | [P37 PASS](PROTECTION.md#p37) | **PASS** | [mandatory](#run-mandatory) · [development](#run-development) |
| <a id="b38"></a>B38 | 同制品复用 | [P38 PASS](PROTECTION.md#p38) | **PASS** | [reference](#run-reference) · [mandatory](#run-mandatory) |
| <a id="b39"></a>B39 | 移植契约 | [P39 PASS](PROTECTION.md#p39) | **PASS** | [mandatory](#run-mandatory) · [platform](#run-platform) |
| <a id="b40"></a>B40 | F103 Protected | [P40 N/A](PROTECTION.md#p40) | **N/A** | 范围外 |
| <a id="b46"></a>B46 | 预算时钟与 CPU 异频、时钟不符拒绝和专用资源互斥 | 新增 | **PASS** | [clocks-m4](#run-clocks-m4) · [clocks-m7](#run-clocks-m7) · [mandatory](#run-mandatory) · [platform](#run-platform) |
| <a id="b47"></a>B47 | 混合实时性类别保留预算、静态资源、权限与故障边界 | 新增 | **PASS** | [multiboard](#run-multiboard) · [mandatory](#run-mandatory) · [service-policy](#run-service-policy) |
| <a id="b48"></a>B48 | 服务设备独占、授权和跨应用请求边界 | 新增 | **PASS** | [multiboard](#run-multiboard) · [mandatory](#run-mandatory) · [service-policy](#run-service-policy) |
| <a id="b49"></a>B49 | H743 开启 D-cache 时 Protected 在途 DMA 撤销与跨代恢复 | [P11 PASS](PROTECTION.md#p11) | **PASS** | [h743-dma](#run-h743-dma) |

<a id="c"></a>
## C 性能、时序与稳定性

只有在工程声明相关指标时才按其约定验收。采样、估计、条件上界和严格上界分开。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="c01"></a>C01 | 预算耗尽至结算的实测超额 | [P24 UNKNOWN](PROTECTION.md#p24) | **PASS** | [guard-io](#run-guard-io) · [clocks-m4](#run-clocks-m4) · [clocks-m7](#run-clocks-m7) |
| <a id="c03"></a>C03 | 八项实时性测量的覆盖范围 | [P25 UNKNOWN](PROTECTION.md#p25) | **UNKNOWN** | [partial-time](#run-partial-time) |
| <a id="c05"></a>C05 | 声明干扰和执行成本下的条件实时分析 | [P26 PASS](PROTECTION.md#p26) | **PASS** | [measure](#run-measure) |
| <a id="c06"></a>C06 | 长时进展与 H743 历史计数回退 | [P33 UNKNOWN](PROTECTION.md#p33) | **UNKNOWN** | [endurance](#run-endurance) |
| <a id="c08"></a>C08 | H743 性能采样与缓存影响 | 新增 | **PASS** | [cache-pair](#run-cache-pair) |
| <a id="c09"></a>C09 | F407 ADC 不停核观测与历史异常跟踪 | 新增 | **UNKNOWN** | [adc-open](#run-adc-open) · [adc-pair](#run-adc-pair) · [adc-live](#run-adc-live) |
| <a id="c10"></a>C10 | 相同负载的资源和时序差异 | 新增 | **PASS** | [measure](#run-measure) |
| <a id="c11"></a>C11 | 系统调用、IRQ、阻塞和调度开销的测量条件与结果 | 新增 | **PASS** | [measure](#run-measure) · [guard-io](#run-guard-io) |
| <a id="c12"></a>C12 | 对已承诺的时限、预算或服务供应逐项核查条件和余量 | 新增 | **UNKNOWN** | [time-claim](#run-time-claim) |
| <a id="c13"></a>C13 | 同制品短时连续性和非停核进展，单独检查观察间隔与计数回退 | 新增 | **PASS** | [short](#run-short) |

<a id="d"></a>
## D 工程质量、复用及可复现性

按声明检查质量、工程评估和复用资料。Protected 现有配置证明与静态、增量和制品检查由 B 强制执行。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="d01"></a>D01 | 跨目录等价构建，比较有效输入、命令顺序、工具链、资源和 ELF | [F44 FAIL](FUNCTIONS.md#f44) · [F45 PASS](FUNCTIONS.md#f45) | **PASS** | [cross-root](#run-cross-root) |
| <a id="d02"></a>D02 | 公共内核和移植的类型、依赖、汇编及链接检查 | [F46 PASS](FUNCTIONS.md#f46) | **PASS** | [platform](#run-platform) |
| <a id="d03"></a>D03 | 模型与真实实现的差分检查 | [P36 PASS](PROTECTION.md#p36) | **PASS** | [models](#run-models) · [account-replay](#run-account-replay) |
| <a id="d05"></a>D05 | 公共源码复杂度和复核范围 | [P42 PASS](PROTECTION.md#p42) | **PASS** | [review](#run-review) |
| <a id="d06"></a>D06 | 移植与 SDK 超限函数和影响清单，保留参考值 15 | [P43 FAIL](PROTECTION.md#p43) | **PASS** | [review](#run-review) |
| <a id="d07"></a>D07 | 基础构建、类型、格式与静态质量检查 | [P44 UNKNOWN](PROTECTION.md#p44) | **PASS** | [basic](#run-basic) · [device-style](#run-device-style) |
| <a id="d08"></a>D08 | 独立审核、MC/DC 和工具链来源保证 | [P44 UNKNOWN](PROTECTION.md#p44) | **UNKNOWN** | [independent](#run-independent) |
| <a id="d09"></a>D09 | 软件需求、架构、实现、用例和结果双向追踪 | 新增 | **PASS** | [trace-links](#run-trace-links) |
| <a id="d10"></a>D10 | 缺陷状态、影响、根因、处置和复验记录 | 新增 | **PASS** | [defect-history](#run-defect-history) |
| <a id="d11"></a>D11 | 已测范围、未覆盖路径及测试适用性 | 新增 | **PASS** | [coverage](#run-coverage) |
| <a id="d12"></a>D12 | 工具身份、有效输入、配置管理与 ELF、HEX、BIN 对应关系 | 新增 | **PASS** | [protected-elf](#run-protected-elf) · [reference](#run-reference) · [installed](#run-installed) · [toolchain](#run-toolchain) · [kit-retest](#run-kit-retest) |
| <a id="d13"></a>D13 | 参考平台限制、变更影响及第三方复用说明 | 新增 | **PASS** | [reuse](#run-reuse) |

<a id="e"></a>
## E 部署与整机

产品团队负责设备、环境、应用、整机和认证。这里不对具体产品判为通过。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="e01"></a>E01 | 应用内部错误与算法正确性 | [P07 N/A](PROTECTION.md#p07) | **N/A** | 集成方 |
| <a id="e02"></a>E02 | 未知外设、外部不可逆副作用、引脚电平、波形、模拟精度与板级安全状态 | [P13 UNKNOWN](PROTECTION.md#p13) | **N/A** | 集成方 |
| <a id="e03"></a>E03 | 第三方特权扩展及新增可信边界 | [P14 N/A](PROTECTION.md#p14) | **N/A** | 集成方 |
| <a id="e04"></a>E04 | 认证与工具资格 | [P44 UNKNOWN](PROTECTION.md#p44) | **N/A** | 集成方 |
| <a id="e05"></a>E05 | 应用 WCET、整机时限、环境适应性和系统认证 | [P45 N/A](PROTECTION.md#p45) | **N/A** | 集成方 |

<a id="research"></a>
## 研究附录

本附录沿用编号以保留原始映射。研究结论单独记录。UNKNOWN、FAIL 均不影响常规功能和保护机制验收。实测最大值不得当作 WCET，已有模型不自动覆盖指令和硬件。

| 编号 | 检查内容 | 历史项与当时结论 | 当前 | 证据 |
| --- | --- | --- | --- | --- |
| <a id="c02"></a>C02 | 声明条件下用户执行不超过 T + Δ 的严格数值界 | [P24 UNKNOWN](PROTECTION.md#p24) | **UNKNOWN** | [research](#run-research) |
| <a id="c04"></a>C04 | 八项时间指标的严格物理上界与 CPU 供应下界证明 | [P25 UNKNOWN](PROTECTION.md#p25) | **UNKNOWN** | [research](#run-research) |
| <a id="c07"></a>C07 | 可选的 G474 物理时间上界研究，含处理器、存储器、总线和干扰建模 | 新增 | **UNKNOWN** | [research](#run-research) |
| <a id="d04"></a>D04 | Lean 模型到 Rust、汇编及最终机器码的端到端细化证明 | [P41 UNKNOWN](PROTECTION.md#p41) | **UNKNOWN** | [research](#run-research) |
