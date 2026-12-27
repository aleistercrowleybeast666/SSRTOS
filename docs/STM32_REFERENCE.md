# STM32 代表验证的适用范围

这份表回答哪些平台软件可以共用一块代表板的试验。先按[离线选型页](STM32_MODES.html)查完整料号。普通开发仍用 `ss assess .` 和 `ss verify .` 核对本工程。

## 这一版的边界

- **代表实测**仅限 F407VET6、G474RET6、H743ZIT6 的明确配置和记录。三块 F407 仍算一种型号。G474 的早期计费镜像按 RC 容量编译，新板是保留引导程序的独立应用通信台架。
- **同组软件**要求原生适配、处理器、浮点 ABI、时钟源、RAM、向量表、预算比较器与入口约束一致。仅在逐料号比对成功后引用代表的共同代码路径。模板的 Flash 窗口限前 128 KiB，应用无外设授权，缓存关闭。实际板级和应用级结论不会继承。
- **差异适配**仍可选 Protected。需要单独核对所列差异。通用复位适配仅提供单核、复位时钟、MPU、预算和内核服务。仅 Standard 的条目不适用 Protected。

前表按三个具体子系列，后表按整个系列。两表有包含关系。已比对一致含各组参考配置自身，只计软件。

| 范围 | 目录 | 可选 Protected | 已独立链接 | 同组候选 | 已比对一致 | 原生有差异 | 通用复位适配 | 仅 Standard |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| F407 | 8 | 8 | 8 | 6 | 6 | 0 | 2 | 0 |
| G474 | 25 | 25 | 25 | 18 | 18 | 0 | 7 | 0 |
| H743 | 16 | 16 | 16 | 8 | 8 | 0 | 8 | 0 |

| 范围 | 目录 | 可选 Protected | 已独立链接 | 同组候选 | 已比对一致 | 原生有差异 | 通用复位适配 | 仅 Standard |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| F4 | 211 | 211 | 211 | 18 | 18 | 18 | 175 | 0 |
| G4 | 182 | 168 | 168 | 48 | 48 | 51 | 69 | 14 |
| H7 | 200 | 200 | 200 | 15 | 15 | 8 | 177 | 0 |
| 合计 | 593 | 579 | 579 | 81 | 81 | 77 | 421 | 14 |

已独立链接含[布局代表](../tests/engineering/protected-layouts.json)和[补充料号](../tests/engineering/protected-orders.json)，每个独立制品只计一次。没有用代表填补尚未构建的部分。

按[三系列起步制品表](STM32_BINARIES.md)检查每项独立构建。这里的同组候选仅指与三种实板原生平台共用起步软件的条目。其他软件分组同样可进行组内比对，但没有这三种平台的直接硬件参照。

## 软件比对方法

同组候选的每个工程单独生成、构建、校验和检查。对照[逐项摘要](../tests/engineering/reference-images.json)时，先检查各自的原始硬件配置、系统配置、ELF、BIN 和 HEX，再确认 ELF 的向量长度与只读非执行段 `.ss_config`。其 44 字节中的前 12 字节含格式和保护标志，必须原样一致。后 32 字节是各自已验证的工程摘要。只在主机内存中排除这 32 字节，逐字节对比其余全部 BIN，包括向量、代码、常量、初始数据和间隙。

另比对每个独立检查器的完整报告。仅删除四个工件或配置摘要，并处理[已记录的空字段差异](../tests/engineering/port-recheck.json)。装载地址、保护区、内存、应用、时钟及计费字段都参与比较。不同制品仍有独立身份。此结论不等于代表板运行的双应用诊断镜像与起步模板相同。

| 同组候选 | 控制器名交集 | 各型号相对代表的目录差异 |
|---|---|---|
| F405、F407、F415、F417 | 38 | 18 条同名集合一致 |
| G473、G474、G483、G484 | 42 | 8 条同名集合一致，24 条多 SPI4，16 条少 UART4/UART5 |
| H743、H750、H753 | 52 | 11 条同名集合一致，4 条少 FMC/SPI5 |

交集只比对 SSRTOS 原生目录中的控制器名，不能用作驱动可用数量。厂商资料定义芯片功能与引脚选项。SSRTOS 维护平台映射、驱动和权限检查。使用者确认封装、接线、时钟与应用需求。引脚、电气特性、未测试通道、控制器的全部模式及 DMA 请求不随同组复用。

## 带设备授权的配置能复用到哪里

已对 81 个同组条目各运行四份 `ss assess` 与 `ss generate`，合计 324 份 Protected 配置。起点是 [D8 原始台架](../tests/acceptance/checkpoints/D8.json) 的 12 份配置。另行回放了 [4 次驱动复验](../tests/acceptance/validation/device-reruns.json)，保留不同 ELF 身份。

每个系列使用原来的测试应用和授权。只更换芯片、封装并逐项检查由此变化的配置摘要。其余配置、设备授权、IRQ、DMA、链接脚本、分区、时间表和生成代码必须与同组原配置的本版生成结果一致。这项比对只到生成阶段，不包含驱动镜像编译、重新上板或外部连通性。G4 使用原有 RC 配置作起点，单独为 RE 生成。四例均使用 HSI、500 Hz、TIM5_CH1、关闭缓存，不占外部引脚。

| 原配置 | 分组条目 | 定时器权限 | DMA 事务撤销与恢复 | 分步访问 | ADC 窗口 |
|---|---:|---|---|---|---|
| STM32F407VET6 | 18 | TIM2 · 7 | DMA1_Stream6_Channel4 · 32 | DMA1_Stream6_Channel4 + SPI1 · 32，复验 17 | ADC1 + TIM2 · 32，复验 16 |
| STM32G474RCT6 | 48 | TIM1 · 7 | DMA1_Channel1_DMAMUX1_Request27 · 32 | DMA1_Channel1_DMAMUX1_Request27 · 32 | ADC1 + TIM1 · 32，复验 16 |
| STM32H743ZIT6 | 15 | TIM1 · 8 | DMA1_Stream0_DMAMUX1_Request44 · 33 | DMA1_Stream0_DMAMUX1_Request44 · 35 | ADC3 + TIM1 · 36，复验 16 |

表内轮数只属于原配置。DMA 使用 USART2 内部发送，分步访问还检查空接收及越权拒绝，仅 F4 组另含 SPI1。ADC 使用片内参考通道。引脚映射、外部设备协议和应用接线仍由具体工程检查。[逐项配置与生成结果摘要](../tests/engineering/reference-drivers.json)

## 带设备授权的独立镜像

同组 81 个原生条目按以上四例逐一构建。已回放 324/324 份归档，81 个条目四例齐全。待补 0 份，保留构建异常 0 份。该批主机镜像比对为 **PASS**。每份均独立生成、链接并运行 `ss verify`。检查设备契约、分区、计费、模型检查和最终可装载镜像。每例只在同一原生组内按前述规则比对，旧实物记录不会写入新镜像的硬件状态。

### F4 分步访问配置的容量修正

最初的 `f407ve-stepped` 在链接阶段被 SS503 拒绝。128 KiB 测试区中，两应用各预留 8192 字节，前部装载段结束于偏移 116976，与应用预留区重叠 2288 字节。本次仅在该组的分步访问试验中把两个应用槽各改为 4096 字节。实际载荷分别为 1616、1028 字节。调整后装载段至首个应用槽仍有 5904 字节，两个应用分别受自己的槽位上限约束。原始配置、失败和各自的配置摘要见[容量复核](../tests/engineering/driver-slot-review.json)。未更改调度、权限、O0、禁 LTO 或链接检查。

### 当前原生组基准

用量和余量以字节计。Flash 用量为实际编程量。前段余量到第一个应用槽为止。最小槽内余量为各应用预留量扣除各自载荷后的最小值，不能与前段余量相加用于分配。

| 基准配置 | 用例 | 已比对 / 计划 | Flash | RAM | 前段余量 | 最小槽内余量 | 模型检查数 |
|---|---|---:|---:|---:|---:|---:|---:|
| STM32F407VET6 | 定时器权限 | 18/18 | 76542 | 67008 | 31504 | 7500 | 139 |
| STM32F407VET6 | DMA 恢复 | 18/18 | 90198 | 50552 | 27448 | 6524 | 137 |
| STM32F407VET6 | 分步访问 | 18/18 | 119590 | 50896 | 5904 | 2480 | 138 |
| STM32F407VET6 | ADC 窗口 | 18/18 | 89346 | 50640 | 27576 | 6972 | 140 |
| STM32G474RCT6 | 定时器权限 | 48/48 | 76906 | 67008 | 31160 | 7500 | 139 |
| STM32G474RCT6 | DMA 恢复 | 48/48 | 90466 | 50552 | 27200 | 6524 | 137 |
| STM32G474RCT6 | 分步访问 | 48/48 | 100750 | 50712 | 15896 | 7088 | 137 |
| STM32G474RCT6 | ADC 窗口 | 48/48 | 89894 | 50640 | 27048 | 6972 | 140 |
| STM32H743ZIT6 | 定时器权限 | 15/15 | 78938 | 67008 | 29128 | 7500 | 139 |
| STM32H743ZIT6 | DMA 恢复 | 15/15 | 96710 | 50560 | 20952 | 6524 | 137 |
| STM32H743ZIT6 | 分步访问 | 15/15 | 107162 | 50720 | 9480 | 7088 | 137 |
| STM32H743ZIT6 | ADC 窗口 | 15/15 | 92326 | 50640 | 24616 | 6972 | 140 |

[设备镜像索引](../tests/engineering/reference-device-images.json)记录每个料号、用例的 ELF、BIN、配置和所属组摘要。模型检查不能证明最终机器码或芯片时限。

## 同一芯片系列的通用复位适配

另有 43 个通用条目与同组原生参考共用起步应用源码、MPU 分区、链接布局、任务预算、HSI 时钟和 TIM5_CH1 的操作条件。只比较相同的起步配置部分。单独审查通用启动声明、目标数据和向量空间，不把两套平台实现当成同一固件。这部分未开放原生设备授权。

| 系列 | 原生组 | 同组通用条目 | 对应设备头所需外部向量 | 通用表预留 |
|---|---:|---:|---:|---:|
| F4 | F405、F407、F415、F417 | 7 | 82 | 98 |
| G4 | G473、G474、G483、G484 | 22 | 102 | 102 |
| H7 | H743、H750、H753 | 14 | 150 | 164 |

F407 的另外 2 个、G474 的 7 个、H743 的 8 个条目属于这一范围。向量空间增加不会增加中断源数量。诊断、启动代码、驱动和真实运行仍按各自工程核对。

对照 [原生目录](../tests/engineering/variants.json)与[复位目录](../tools/config/src/chip/reset/parts.rs)的 11 对 ST 设备头，逐一核对处理器、MPU、FPU、NVIC、TIM5 时钟门控、复位、调试冻结和中断号。另行对照计时器、USART2、DMA1、ADC、RCC、调试模块以及 SPI1 或 DMAMUX1 的选定寄存器定义。F4、G4 输入文件存在版本差异。G4 共享计时器类型的 CCR1–6 字段掩码不同，其余所选字段及 IRQ 相符。详情见[对照记录](../tests/engineering/reference-reset.json)。

G4 预算使用 TIM5。按 [ST RM0440 第 30.5.18 节](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)，该实例 CCR1 位于偏移 0x34，比较值为 32 位。[SSRTOS 预算代码](../platform/stm32/src/budget.rs)按 32 位写入并处理回绕，不从通用宏推定其他实例或通道位宽。上述差异不能用于批准未经检查的 HAL 配置。

## 对照哪些硬件事实

- F4 按 [F405/407 数据手册](https://www.st.com/resource/en/datasheet/stm32f407ve.pdf#page=34)、[F415/417 数据手册](https://www.st.com/resource/en/datasheet/stm32f417vg.pdf#page=34)及 [ES0182 勘误](https://www.st.com/resource/en/errata_sheet/es0182-stm32f405407xx-and-stm32f415417xx-device-errata-stmicroelectronics.pdf)划分。F401、F411 的向量表不同，即使有 TIM5 也单列。
- G4 对照 [G473](https://www.st.com/resource/en/datasheet/stm32g473re.pdf)、[G474](https://www.st.com/resource/en/datasheet/stm32g474re.pdf)、[G483](https://www.st.com/resource/en/datasheet/stm32g483re.pdf)、[G484](https://www.st.com/resource/en/datasheet/stm32g484re.pdf) 及 [ES0430 勘误](https://www.st.com/resource/en/errata_sheet/es0430-stm32g471xx473xx474xx483xx484xx-device-errata-stmicroelectronics.pdf)。预算路径使用 TIM5，不将采用 TIM2 的 G431、G441、G471、G491 和 G4A1 并入。
- H7 对照 [H742/743](https://www.st.com/resource/en/datasheet/stm32h743zi.pdf)、[H750](https://www.st.com/resource/en/datasheet/stm32h750vb.pdf)、[H753](https://www.st.com/resource/en/datasheet/stm32h753zi.pdf) 及 [ES0392 勘误](https://www.st.com/resource/en/errata_sheet/es0392-stm32h742x743xig-st32h750xb-and-stm32h753xi-device-errata-stmicroelectronics.pdf)。H742 主 RAM 容量有差异，双核 H745/747/755/757 另有[启动约束](https://www.st.com/resource/en/reference_manual/rm0399-stm32h745755-and-stm32h747757-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)。

系列划分结合[本版芯片表](../platform/stm32/silicon.toml)、[原生变体](../platform/stm32/variants.toml)与上述手册。具体硅版本仍需复查适用勘误，不能由同一本手册直接推导等价。

## 需要重新试验的情况

更换使用的外设 IP、DMA 路径、预算定时器、向量范围、时钟源、启动布局、第二核心状态、缓存或链接内存时，保留无关的公共内核检查，单独复核变化部分。新驱动或新型号要重新构建、对比，并对新增行为做对应代表试验。具体板的烧录、启动、外部通信、性能数据和故障现场始终属于原工况。

原始台架入口为[计费](../tests/acceptance/checkpoints/B3.json)、[历史设备与恢复](../tests/acceptance/checkpoints/D8.json)、[有线诊断](../tests/alpha/PORT_NIGHT.md)和[独立应用通道](../tests/alpha/G474_APPLICATION.md)。硬件资料和模型都不能替代这些记录。

维护者在仓库或完整 SDK 里可复核摘要与选型结果。驱动配置复现需使用记录的 CLI。复位适配对照还需 [ST 本地输入清单](STM32_DRIVERS.md)和原版设备头文件。持有原始制品时，可另执行最后三条做字节比对。`$driverCache` 是 `target` 下的目录名，`$fresh` 是未使用的输出文件名。

```powershell
python scripts/stm32_modes.py --check
python tests/engineering/port_evidence.py --cli $cli
python tests/engineering/reference_drivers.py --cli $cli
python tests/engineering/reference_reset.py --cli $cli --lab $lab
python tests/engineering/reference_device_images.py --cli $cli --cache $driverCache --out $fresh
python tests/engineering/reference_images.py --cli $cli --layouts $layouts --cache $cache
python tests/engineering/reference_family.py --cli $cli --layouts $layouts --cache $cache
```
