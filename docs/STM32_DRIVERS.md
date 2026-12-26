# STM32 驱动重构与迁移边界

查当前料号和构建记录请先看[支持表](STM32_SUPPORT.md)。以下保留迁移过程和每阶段适用范围。

## 变更前的可复核起点

本页记录 `87d0dd56202425eb6f620cdd96fb83f4dc747933`。不同阶段的新增能力单列，不追改旧实验。
[实板复核](acceptance/FIELD_REVIEW.md) · [既有矩阵](acceptance/MATRIX.md) · [设备授权](DEVICE_PERMISSIONS.md) · [存储](STORAGE.md) · [参考板接线](DRIVER_DEVELOPMENT.md)

检查所有本地开发分支。主线及 R1 的栈填充已在当前沿革中。较早的设备、DMA、锁恢复、端口、SDK、界面、服务、台架和外设检查点按文件与当前实现核对，不回退新功能。公开前旧分支含许可未确认示例，不合并其分发树。另引入 `961f6e3` 的[原存储撤销试验](../tests/alpha/storage_cuts/README.md)，其 4,266 个切点与旧 SDK 绑定，必须在原始修订复放。当前驱动通过新试验单独核对。

[相同工程编译及复核结果](../tests/engineering/port-baseline.json)覆盖四个系列，采用 Rust 及 GCC 原工具链，受测制品均经独立程序逻辑核对，不构成正式独立审核。标准与保护配置分别按项目设置。下表为字节数。

| 工程 | Flash | RAM | 目的 |
|---|---:|---:|---|
| minimal | 2,484 | 2,704 | 不使用驱动 |
| protected_records | 80,170 | 67,440 | Protected 隔离、证明和制品 |
| F103 台架 | 4,968 | 5,576 | Cortex-M3 构建 |
| F407 bxCAN | 7,436 | 7,648 | 静默回环、TIM2 |
| G474 台架 | 9,680 | 6,756 | FDCAN、USART2、DMA、TIM1、ADC |
| H743 台架 | 11,420 | 6,768 | FDCAN、USART2、SDMMC、Cache |
| stepped_io | 20,900 | 11,424 | 分步请求、SPI、I²C |
| dual_storage | 78,674 | 67,736 | 双存储应用 |

基线命令为 `cargo test --frozen -p ss-config -p ss-cli -p ss-driver -p ss-arm -p ss-stm32 -p ss-verify --all-features`，主机 178 项通过。重编 CLI、复核器后运行 `python tests/engineering/port_baseline.py --out 新文件.json` 可比较镜像、Flash、RAM、33 个原始 C 驱动函数名和源码变化。模型、内核和 IPC 冻结。API 兼容还需编译原应用并核对 ABI。性能只保留[旧测量](PERFORMANCE.md)，当前没有实物，不以模型步数、指令个数或代码大小推断硬件时延。

## HAL 和 LL 差距基线

对照 [ST HAL 与 LL 手册](https://www.st.com/resource/en/user_manual/dm00105879-stm32cube-hal-and-lowlayer-drivers-api-reference-manual-stmicroelectronics.pdf)、
[ST F4 HAL](https://github.com/STMicroelectronics/stm32f4xx-hal-driver) 和 [CMSIS 设备定义](https://github.com/STMicroelectronics/cmsis-device-f4)。
[本地取样清单](../tests/engineering/port-inventory.json)来自 CubeMX DB.6.0.150、F1 HAL 1.1.10、F4 1.8.6、G4 1.2.6、H7 1.11.5 和 C0 1.4.1。合计 448 个头文件，包含系列内条件分支。按文件统计方法名、宏和结构，重复声明与仅其他子型号启用的功能可能都在分母里。不是覆盖百分比。C0 用于验证外部输入，不纳入旧平台。2,674 个目录引用对应 2,016 个 MCU XML 分组。旧后端只有七个 STM32 配置，实物范围按具体制品另查。

| 优先级与模块 | Native 变更前 | 厂商对照与关键缺口 |
|---|---|---|
| P0 GPIO / EXTI | 输入、推挽、有限 AF | 上下拉、开漏、速度、边沿和共享中断 |
| P0 UART / USART | 固定 AF、8N1、部分 RX IRQ 与 TX DMA | 其余实例、可选帧格式、环形 DMA、IDLE、错误恢复 |
| P0 SPI | F1 / F4 SPI1 同步及分步 | G4 / H7、硬件片选、异步 DMA、半双工 |
| P0 I²C | F1 / F4 v1、组合、超时、受限清总线 | v2、更多实例、中断和 DMA |
| P0 bxCAN / FDCAN | 标准 ID，bxCAN 固定四字节；FD 有合法 DLC 检查。NART / DAR 固定单次 | 重发、邮箱完成、扩展 ID、过滤、BRS、时序、总线关闭与安全撤销 |
| P0 TIM | TIM1 或 TIM2 首通道、比较与 PWM | 多通道、输入捕获、编码器和单脉冲 |
| P0 ADC | 单次、分步、部分内部参考 | 扫描、定时触发、DMA |
| P0 DMA / Cache | 固定 TX 路由、部分 H7 缓存限制 | 请求与流分配、RX、缓冲域、冲突与回收 |
| P0 RTC / IWDG / WWDG | 无独立服务 | 备份域保护、超时误差、所有者、喂狗窗口 |
| P0 SDIO / SDMMC / QSPI | 兼容单块读取、具名异步读写、显式 NOR 擦除、失败隔离 | 全事务撤销、在途写和复用，按实验范围报告 |
| P1 | 少量 DAC、USB、SDRAM 辅助及 Flash 读取 | 高级定时器、串口特殊模式、真实 FatFs、多块、CDC、外存、擦写与低功耗 |
| P2 | 尚无通用驱动 | Ethernet、DCMI、I²S、SAI、USB Host、LTDC、DMA2D、HRTIM |

旧 Standard 允许显式选择应用侧厂商编译单元，未提供等价的控制器后端。禁止把词法提取的 HAL 函数视作兼容调用成功，或把旧实测范围外推到新实例。

## 调用与生成边界

1. 上层使用统一 C/Rust API。配置编译时解析逻辑名、物理拥有者、方向与端点。运行时从活动线程取身份。按实例保存事务状态和代次，完成、取消和故障均需处理硬件请求。无法证明空闲时隔离。
2. 芯片适配分成 IP 版本与实例描述，按版本共享寄存器协议。仅选中的静态描述进入映像。地址、IRQ、门控、复位、DMA、AF、时钟域和内存属性由可信平台资料提供。用户输入不得直接生成任意特权 MMIO。
3. 工具读取本地 CubeMX、CMSIS、SVD、IOC 及包声明，提取来源、版本、摘要与许可。修正层单独维护。资料不全时保留未决项，禁止猜测 W1C、FIFO 或读副作用。生成目录与人工源码分开，拒绝静默覆盖。
4. Native、LL、HAL 共享唯一所有权。普通应用只接触授权端点。厂商调用须通过已建模入口。HAL 默认时基、异常、RCC 与 NVIC 不可夺取 OS 所有权。Protected 缺少撤销、预算、缓存或隔离路径时拒绝对应配置。
5. 目录识别、生成可检查的描述、链接可执行固件、实物功能和 Protected 条件分别记录。厂商包、用户工程和个人路径不随 MIT 发布。

## 生成和移植预检

用 `ss stm32 modes --filter L476 --json` 查看[起步模板和历史实板记录](PROTECTED_PORTS.md)。`ss assess` 的 `protected.adapter` 表示有该平台适配，`classification.protected_possible` 另核对当前起步容量。`protected_scope` 为 `reset_cpu_mpu_compare` 时不开放外设，即使同型号的 Standard 有对应驱动。IOC 的引脚和设备声明不自动授权。

在 SDK 已加入 PATH 的命令行中运行，Python 3.11 或以上版本用于本机数据库转换。已有平台构建不依赖 CubeMX。在本机有多份数据库时，用 `--db` 指定所需版本的 `db/mcu`。

```powershell
ss stm32 list --filter STM32F407V --json
ss stm32 inspect --mcu STM32G474RET6 --select USART2,I2C1,SPI2 --json
ss stm32 headers --hal $HalInclude --json
ss stm32 generate --ioc .\board.ioc --header $DeviceHeader --hal $HalInclude --out .\chip-review
ss stm32 select --out .\chip-review --generation $SavedId
ss assess .\board.ioc --json
ss assess . --json
```

* 只有 SVD 时用 `--no-db --svd device.svd --mcu <完整料号>`。SVD、CMSIS 和封装文件可能覆盖不同的密度与引脚。核对输入来源、警告、器件修订与封装，禁止从仅有的外设基址推断复用功能。HAL/LL 头文件清单用于对照，外部输入及其衍生资料留在本地。
* `versions/<摘要>` 含输入输出清单、寄存器和中断索引、C 标识、Rust 常量和 Studio 数据。存在已审查的启动约束时附带主 RAM 链接片段。生成结果供选型、审阅及编译验证，固件只使用 SDK 内已接入的可信绑定。更新后可用旧摘要切换。检测到当前目录或目标版本被手改时拒绝覆盖，手工修正在单独的 `--patch rules.toml` 中维护。补丁需要器件、出处和逐寄存器语义，示例见[可执行夹具](../tests/engineering/port_import.py)。
* 默认只生成地址与掩码。完整、对齐且有审查规则的 32 位寄存器可生成按操作区分的访问器。写 1 清除用直接写，读清除有专用取值入口。未建模的读写顺序、FIFO 同步、并发及勘误由 IP 层处理。中断归属列表不自动使能 NVIC。
* `assess` 对选型和 IOC 识别可能的适配层、冲突和保留计时器。缺少应用、时间窗、权限或制品时不会宣告 Protected 已通过。对完整工程分别试算两种配置，原模式不变。验证记录与当前构建相符时才显示制品范围的 PASS。实物、集成及运行条件仍需匹配。未安装适配器的芯片仍可以查询目录能力。

[生成记录](../tests/engineering/port-import.json)覆盖五个料号的所选实例，含 C031 的裸寄存器交叉编译。该记录不声称五种固件可运行。四组已建模芯片共 62 条实例路线与 CMSIS 对照，所选封装与本机数据库中存在的子集单独记录。[首批迁移差异](../tests/engineering/silicon-delta.json)中八个项目链接后 BIN 均与迁移前一致。后续增加驱动后须重新核算。

## CAN 可选事务服务

[使用说明和复验条件](CAN.md)覆盖两种 ID、时序求解、两个过滤器、收发 FIFO、发送状态与生命周期。三款芯片的 [6 项 ARM 制品复查](../tests/engineering/can-build.json)包含 F407 C 和 G474 / H743 Rust 示例，分别生成 Standard 与 Protected。运行 `python tests/engineering/can_build.py` 复验，无需 MCU。16 个固件配置字逐个改动后由独立 ELF 检查器拒绝。三个 Protected 工程分别执行 136 项配置证明，未证明收发器、状态机机器码或总线时限。域内硬件能力仍待一次实体实验。

## 按实例分配串口

`hardware.toml` 使用具体控制器名和引脚。`system.toml` 逐设备给独占读写授权，单向配置只给所需权限。F103C8、F407VE、G474RE、H743ZI 的[主机端选线清单](../platform/stm32/pads.toml)按已核对封装列出允许的组合，未列出的组合需要增补和验证。无需把整个数据库链接进固件。

```toml
[pins]
PB10 = "USART3_TX"
PB11 = "USART3_RX"

[[devices]]
name = "USART3"
pins = ["PB10","PB11"]
irq = 39
settings = { init=1, baud=115200, parity=1, data_bits=8, stop_bits=2, rx_irq=1, idle=1 }
```

- `parity` 0、1、2 表示无、偶、奇。`data_bits` 指 7 到 9 个有效数据位，带校验时再加 1 位。F1/F4 总位数 8 或 9，G4/H7 另支持 7。停止位 1 或 2。`oversampling` 默认 16，除 F1 可选 8。`direction` 取 1 发、2 收、3 双向。分频舍入误差限制为 2%，另计时钟源误差。
- C 使用 `ss_driver_uart_send_try` 和 `ss_driver_uart_receive_try` 的整数字段，Rust 另有 `uart_send_word` 和 `uart_receive_word`。9 位数据可用整字轮询、[中断收发与可选 IDLE](STM32_BUSES.md#uart-中断收发) 和 DMA，见[九位 DMA](STM32_BUSES.md#九位串口-dma)。中断字节流使用 `ss_driver_uart_read_try`。可选 IDLE 记录帧边界，按实际缓冲区分段，仍须处理缓冲耗尽及线路错误。应用重启清理自己的接收队列、外设事件和 NVIC 挂起位。旧 DMA 组合继续受其路由限制。
- [6 个独立构建](../tests/engineering/uart-build.json)分别覆盖 3、6、5、8 个接收器及 G4/H7 Protected 配置，另有 18 个制品表破坏样本。主机模型验证 IDLE 分段、丢字节处理及 IRQ 83 的寄存器组。实物同时收发、空闲检测、吞吐和过载恢复待测。

## 多总线事务

[原生 SPI 与 I²C 手册](STM32_BUSES.md)列出每组控制器的引脚、格式、时钟、截止时间及恢复条件。[交叉编译记录](../tests/engineering/bus-build.json)中四个 Standard 和三个 Protected 固件均经 ELF、映像和权限检查。后续另加[多软件片选](../tests/engineering/multics-build.json)和[十位地址](../tests/engineering/i2c-ten-build.json)。上述记录属于主机模式。后续另有实验性 [SPI 从机](../tests/engineering/spi-target.json)和 [I²C 从机](../tests/engineering/i2c-target.json)，真实外接器件仍按实例复核。

## GPIO 与 EXTI

先选完整料号，再在 SSStudio 的 PCB 页添加端口。F103 的 R、V 封装补出 PC、PD 和可用的 PE，F407/417 的 I 封装可到 PI11，G4 的 Q 封装可到 PG9，H743 的 I、B 封装分别可到 PI11 和 PK7。具体以封装掩码为准。引导、调试、时钟专用或未建模的引脚不会因同系列较大封装存在该端口而自动开放。静态检查同时核对封装位置、时钟门控、复位、GPIO 寄存器步距和外部中断选路。复用引脚另需对应 IP 与信号通过核对。

例如使用[H743B 示例 IOC](../tests/host/fixtures/h743-upper.ioc)，让 UART8 使用 PJ8、PJ9，SPI5 使用 PK0、PK1、PJ10、PJ11，I²C4 使用 PH11、PH12，同时配置 PK7 通用输出。下面的命令仅适用于确认使用内部 LDO 的目标板。检查本机接线、设备地址与授权，再将预览末尾的 `--preview` 改为 `--review <摘要>`。复导时传递同样的供电条件。

```text
ss new wide protected_app --ioc tests/host/fixtures/h743-upper.ioc --ldo --enable GPIOK,UART8,SPI5,I2C4 --endpoints I2C4=0x52 --owner client --preview
ss import-ioc tests/host/fixtures/h743-upper.ioc wide --ldo
```

[引脚交叉构建](../tests/engineering/upper-ports-10g.json)、[IOC 双模式检查](../tests/engineering/upper-ioc-10g.json)和[Standard 的 HAL 与 LL 混用](../tests/engineering/vendor-10g.json)均为离线证据，真实电气行为待板测。

沿用 GPIOA、GPIOB 等物理端口。每位掩码以物理脚号为下标。以下配置给 PB6 上拉并捕获两种边沿，PB8 为开漏输出，初始为高。线路仍需适当上拉。

```toml
[pins]
PB6="GPIO_Input"
PB8="GPIO_Output"

[[devices]]
name="GPIOB"
pins=["PB6","PB8"]
settings={init=1,rising=64,falling=64,pull_up=64,speed_medium=256,open_drain=256,initial_high=256}
```

- 可选 `pull_up`、`pull_down`、`open_drain`、`initial_high`、`rising`、`falling`，以及 `speed_low`、`speed_medium`、`speed_high`、`speed_very_high` 掩码。整组速度 `speed=0..3` 可由各脚掩码覆盖。F1 对应 2、10、50 MHz，不提供第四档，输出模式不允许内部上下拉。
- 对每条 EXTI 输入授予独占读权限。例中端点 6 和 8 应分开授权。每个线号允许一个端口。向量 23 共享线 5..9，向量 40 共享线 10..15，由生成器分派。首次调用 `ss_driver_gpio_edge_try` 或 Rust 的 `gpio_edge_try` 启用该线并返回 WOULD_BLOCK。中断保存输入采样并屏蔽该线，取走样本后重新启用。锁存期间的多次变化会合并。采样值代表中断处理时的电平，不能用作准确的脉冲计数或边沿时间戳。应用停止时丢弃未消费样本。
- [六个 ARM 工程](../tests/engineering/gpio-build.json)含两种语言、两种模式和两个端口共享向量。原始 GPIO 测试的制品布局仍归旧版本。本次引脚表每行从 6 字节扩展至 8 字节，变更后的镜像必须重新验证。新增引脚配置及共享 EXTI 的实物表现未测。

### 同一引脚选不同信号

当同一控制器在某个引脚有多种复用选择，SSStudio 会把信号列在同一个按钮旁。点击引脚，再在下拉框选择角色。配置只保存信号，生成器按料号和封装确定 AF。例如在 [C071 示例](../tests/host/fixtures/c071-af.ioc)中，SPI1 的 PB6 可在 MISO、MOSI、SCK 间选择，对应 AF9、AF8、AF10，单次只能选一个。I²C1 的 PB7 可用作 AF6 的 SDA 或 AF14 的 SCL，总线恢复按已选信号分配两根线。原生路径和兼容路径共用引脚计划，每个物理脚仍限一个所有者。F411 支持 PB9 作为 I²C2 SDA，F401、F407 不能照搬该连线。

平台维护者在本地运行以下命令。命令中的 JSON 是指向已安装资料的本地清单，不能随产品分发。

```powershell
python tools/stm32/alternates.py --local <本地清单.json> --suggest <新候选文件.toml>
python tools/stm32/pads.py --local <本地清单.json> --write
python tools/stm32/variants.py --local <本地清单.json>
cargo test --frozen -p ss-config --test pin_startup -- --nocapture
```

第一步只收集已适配功能的引脚事实，检查同组每个可见该管脚和控制器的料号，条件不全时保留差异。复查芯片版本、手册及勘误后，才把适用规则纳入 `platform/stm32/alternates.toml`，再执行后续步骤。首选组合留在 `pads.toml`。F1 通过 AFIO 全局控制重映射，不走这套单脚 AFR 规则。候选数量不能反映整个芯片的 HAL 覆盖率。见[本地资料核对](../tests/engineering/alternates-10j.json)和[五个制品的引脚复核](../tests/engineering/af-10j.json)。

### F103 整组映射

F103 的单个控制器采用同一组 AFIO 映射。CLI 对所有已启用引脚求共同选择，多个组都能满足时优先采用默认组。SSStudio 会列出当前封装中的相容组合，已经选中一个引脚后，冲突项会停用。需要整组迁移时，先取消原引脚。硬件配置保持普通的 `[pins]` 和 `[[devices]]`，无需在应用中写 MAPR。

[多控制器 IOC](../tests/host/fixtures/f103-afio.ioc) 在 F103V 上使用三组串口、四个定时器和 I²C1。可执行 `ss assess tests/host/fixtures/f103-afio.ioc --enable USART1,USART2,USART3,TIM1,TIM2,TIM3,TIM4,I2C1 --endpoints I2C1=0x52`。改用 C、R 封装时需重选实际引出的管脚。

- USART1 可换到 PB6/PB7，USART2 可到 PD5/PD6，USART3 可到 PC10/PC11 或 PD8/PD9。流控脚随同一组选择。I²C1 可到 PB8/PB9，与 CAN1 的 PB8/PB9 仍然互斥。
- TIM1 支持部分及完全重映射，TIM2 允许 CH3/4 使用 PB10/PB11，TIM3 允许 PB5 或 PC6..9 对应的映射，TIM4 可以到 PD12..15。SPI1 和 TIM2/3 涉及保留调试脚的连线不开放。PD0/PD1 保留给晶振。
- 初始化前由平台一次写入已选映射并回读。无重映射时裁掉启动表。第三方代码不要在启动后改写共享 AFIO 字段。默认映射、重映射与调试保留位依据 [ST F1 GPIO 扩展定义](https://raw.githubusercontent.com/STMicroelectronics/stm32f1xx-hal-driver/master/Inc/stm32f1xx_hal_gpio_ex.h)核对。[构建与映射读回](../tests/engineering/afio-10k.json)为 Standard 离线证据，未取得新增板测或 Protected 结论。

## 通用和高级定时器

支持 F103 的 TIM1 至 4、F405/F407 的 TIM1 至 14、G474 的 TIM1 至 8 和 TIM15/16/17/20、H743 的 TIM1 至 8 和 TIM12 至 17。以封装路由为准。保留原先单路与无引脚 `internal_pwm` 接口。Protected 保留当前型号的预算比较源和 IRQ，通常为 TIM5，部分 G4 使用 TIM2。以 `ss platform` 和编辑器提示为准。TIM6/7 是基础计数器。TIM9/12/15 提供两路，TIM10/11/13/14/16/17 提供一路。其他定时器使用已映射的 CH1 至 CH4。参考 [ST AN4013](https://www.st.com/resource/en/application_note/an4013-stm32-crossseries-timer-overview-stmicroelectronics.pdf)。

```toml
[pins]
PA6="TIM3_CH1"
PA7="TIM3_CH2"
PB0="TIM3_CH3"
PB1="TIM3_CH4"

[[devices]]
name="TIM3"
pins=["PA6","PA7","PB0","PB1"]
settings={init=1, period_us=1000, pwm=3, capture=4, falling=4, compare=8}
```

- 位 0..3 表示 CH1..4。`pwm` 为 PWM1，`compare` 是匹配翻转，`capture` 为直接输入，三种掩码不能重叠。输入默认上升沿，`falling` 选择下降沿，`input_filter` 为 0..15。输出和互补输出的低有效掩码分别是 `active_low`、`n_active_low`。
- SSStudio 的通道选择器按 CH1 至 CH4 选择 PWM1、PWM2、翻转比较、直接捕获或配对捕获。保留可展开的高级掩码。普通 PWM 用 `pwm` 选择输出，`pwm2` 是其中采用 PWM 模式 2 的位，默认全为模式 1。两种模式都写 CCR 比较值。向上计数时，模式 1 在 CNT 小于 CCR 时有效，模式 2 在其余部分有效。模式 2 初始化时写入 ARR 加一，运行前请先显式设置比较值。单脉冲保留原有周期末尾脉冲宽度语义。
- `capture` 选择可读端点，`falling` 选择下降沿。具备 CCxNP 的已适配系列除 F103 外可用 `both_edges` 捕获双沿，同一通道不再设置 `falling`。这只记录时间戳，不附带边沿类型。编码器不接受双沿或捕获事件分频。各通道的 `ic1_filter` 至 `ic4_filter` 覆盖共用 `input_filter`，0 关闭滤波，1..15 是 ICxF 字段。每个捕获端点可用 `ic1_div` 至 `ic4_div` 设置每 1、2、4 或 8 个有效事件记录一次。参见 [RM0090 的捕获模式和极性设置](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=694)。
- `indirect` 将选中的捕获端点改接同组的另一输入，CH1/CH2 一组，CH3/CH4 一组。比如 `capture=3, indirect=2, falling=2` 只分配 CH1 引脚，CH1 与 CH2 分别捕获 TI1 的上升沿和下降沿。两个端点各自需要读权限。这里保留自由运行计数器，差值和计数回绕由应用处理。没有自动打开从模式复位、TRC、异步 DMA 或任意 IRQ 回调。见[混合 IOC](../tests/host/fixtures/timer-mixed.ioc)与[跨系列 ARM 制品](../tests/engineering/timer-channels.json)。
- 原有 `period_us` 使用 1 MHz 时基，输出和捕获值单位为 µs。精确配置用 `prescaler` 作为原始 PSC，`period_counts` 作为 ARR 加一，脉宽和捕获值单位为计数。普通 16 位配置允许 2..65535 计数，纯计数和捕获可以到 65536，32 位 TIM2、TIM5 可更长。全通道定时器可选 `counter_mode` 为 0 递增、1 递减、2..4 中心对齐模式 1..3。向下或中心对齐使用显式计数或自动求解。中心对齐每个上下周期是 2 × ARR 个计数。IOC 导入仅在原分频确实对应 1 MHz 且语义等价时转换为微秒。
- 也可以填 `frequency_hz=1000` 或 `period_ns=1000000` 自动求解单个完整计数周期，不与手动 PSC、其他周期参数、编码器或 ADC TRGO 混用。以整数源时钟精确求解，选最小可用 PSC，不作近似。自动模式的捕获、比较与 PWM API 都使用计数。比如 TIM3 输入 12.5 MHz，`frequency_hz=1000,pwm=1` 得到 PSC 0、ARR 12499，向上计数 50% 占空比写 6250。相同频率中心对齐为 PSC 0、ARR 6250。`ss platform 工程 --json` 的 `timers` 和 SSStudio 参数区显示标称结果，不计 RCR、单次启动、触发、外部时钟误差和 GPIO 传播。编码器不预测外部频率。
- 旧 `period_us` 要求 TIM 输入是整 MHz，否则无法精确表达 1 µs 单位。涉及此限制的工程请迁移并重新核对 CCR 数据，见[原失败](../tests/engineering/timer-clock-before.json)和[新制品检查](../tests/engineering/timer-clock.json)。
- `encoder=1` 单独使用 CH1 和 CH2，默认双相 TI12，设置 `encoder_input` 为 1、2、3 选择 TI1、TI2、TI12，PSC 为零。`period_counts` 指 ARR 加一，65536 可用。`one_pulse=1` 仅适用于独立 PWM，使用 PWM2 产生周期末尾的脉冲，脉宽必须小于周期。
- TIM1、TIM8 和具备相应引脚的高级定时器可设置 `complementary`。TIM15/16/17 只使用 CH1N。具备对应引脚的 G4 TIM1、TIM8、TIM20 还可选 CH4N。位 3 对应第四路，例如 `pwm=8, complementary=8, n_active_low=8, deadtime_ticks=32`。参见 [G474 引脚复用表](https://www.st.com/resource/en/datasheet/stm32g474qe.pdf)和[三个实例的 IOC](../tests/host/fixtures/g474-ch4n.ioc)。必须同时声明主 PWM 和 `deadtime_ticks`。以采样时钟 tDTS 为单位，1..127 步长 1、128..254 步长 2、256..504 步长 8、512..1008 步长 16。不可精确编码的值被拒绝。`clock_divider` 为 1、2、4，决定 tDTS，不改变计数器 PSC。IOC 的 DeadTime 是 DTG 原始字段。[ST 死区编码表](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=321)。
- 高级定时器 `repetition` 为原始 RCR 0..255。通道在显式 run 前关闭，互补端可能在主端为低时有效。未覆盖硬件刹车或外部电路安全状态。所有电路保护、启动序列、极性及安全余量由集成方验证。
- 一个应用独占定时器。端点 0 授予 `manage`，可按需增加 `read` 和 `reset`。单独授予通道号 1..4 的读或写。先通过 `ss_driver_pwm_write` 设置脉宽或翻转比较点，再调用 `ss_driver_timer_run`。运行时写入按预装载更新，重新启动从周期起点开始。运行中再次启动返回忙。使用 `ss_driver_timer_read` 读取计数器，`ss_driver_timer_capture_try` 读取已到达的捕获值。过捕获返回溢出。Rust 等价接口见 [SDK](../sdk/rust/src/lib.rs)。停止与应用撤销关闭输出，reset 恢复为静态配置，不允许通过 configure 修改新通道布局。
- [可复验的 C 和 Rust 夹具](../tests/engineering/timer_build.py)只做离线编译和验证。真实脉冲、捕获和编码器交互集中到后续台架。IOC 识别直接通道别名和明确的角色，尤其注意核对原始脉宽、极性、触发、滤波和时钟。用户业务逻辑及输出动作不会从 IOC 自动执行。

## 从 7 个参考型号扩展到兼容封装

`ss new sensor_demo minimal --mcu STM32H743ZGT6` 选择无外设的 HSI 起步布局。也可用 `ss assess board.ioc --json` 或 `ss assess sensor_demo --json` 区分是否有芯片资料、安装了适配、当前配置能否通过、是否有匹配制品及有无实板证据。示例工程默认只用开头至多 128 KiB Flash，迁移时按实际芯片和启动分区显式设置可用字节。表中容量为片内容量，链接时 RAM 只计适配器中的连续地址区。

| 资料依据 | 可选 T6 型号的封装字母 | 容量字母 | 复用范围 |
|---|---|---|---|
| [STM32F103x8/xB](https://www.st.com/resource/en/datasheet/stm32f103v8.pdf) | C R V | 8 B | M3，64/128 KiB。限 Standard，延用 C8 的有限引脚集 |
| [STM32F405](https://www.st.com/resource/en/datasheet/stm32f405zg.pdf) | R V Z | G | M4F，1 MiB。共用 F407 已核对的控制器，不提供以太网和 DCMI |
| [STM32F407](https://www.st.com/resource/en/datasheet/stm32f407ze.pdf) | V Z I | E G | M4F，512 KiB/1 MiB。G 口以后的焊盘尚未列入 |
| [STM32G474](https://www.st.com/resource/en/datasheet/stm32g474re.pdf) | C R M V Q | B C E | M4F，128/256/512 KiB。C 封装排除 UART4/5，保留 VDDIO2 等特殊供电引脚 |
| [STM32H743](https://www.st.com/resource/en/datasheet/stm32h743zg.pdf) | V Z I B | G I | M7，1/2 MiB。V 封装排除 SPI5，QUADSPI 可用 PB2/PB6、PD11…13 与 PE2。PC2_C/PC3_C 不作为普通 PC2/PC3 |

新增兼容型号先查 [分组定义](../platform/stm32/variants.toml)，写明允许的封装、容量、GPIO 掩码及不适用实例。执行 `python tools/stm32/variants.py --local <输入清单> --write` 会逐项比较本机 CMSIS、CubeMX、复用表和外设 IP 版本，生成主机端的 Rust 型号表。日常 CI 可不加参数，从自研描述检查生成结果。原始厂商输入及路径不打包。各 MCU 共享同一驱动程序，固件中没有全局选型数据库。检查数据见 [版本、头文件和封装摘要](../tests/engineering/variants.json)。

`python tests/engineering/variant_build.py --out <新文件> --jobs 3` 在临时工程中按每个订货型号创建、编译并复核串口中断程序。Standard 加入对所声明 Flash 最后一个对齐字的只读调用。Protected 仅在已有 MPU、向量及预算适配的组上执行。这个过程不访问任何探针。更换封装不继承实板结论，额外电源、板上走线、勘误和测试映像都须重新核实。

[离线跨型号结果](../tests/engineering/variants-build.json)包含 38 个 Standard 和 32 个 Protected 固件。后者各检查 134 个配置定理。实测范围仍按历史板次单列。

## 由 IOC 创建可审查的原生工程

例中使用 Protected 的单应用模板，应用名为 client。资料不完整时先运行第一条命令，查看需要补充的板级信息。向导和 CLI 不从项目名推断晶振、供电或外部总线地址。

```powershell
ss assess .\board.ioc --enable USART2,I2C1 --endpoints I2C1=0x3c --json
$options = @("new", "Demo", "protected_app", "--ioc", ".\board.ioc", "--enable", "USART2,I2C1", "--owner", "client", "--endpoints", "I2C1=0x3c")
$preview = (ss @options --preview --json | ConvertFrom-Json).data
$preview.hardware_toml
$preview.system_toml
ss @options --review $preview.review
ss build Demo
ss verify Demo
ss assess Demo --json
```

* Standard 起步模板为 `minimal`，应用名 blink。单应用时可省略 `--owner`。现有模板和可选型号见 `ss catalog --json`。同时指定 `--mcu` 与 `--ioc` 必须与订货号和封装相符。
* 缺少 `--enable` 的导入只登记资源。选择实例后，按给定的应用、端口、串口方向、ADC 实际通道、定时器角色及 DMA 路由生成权限。多应用项目可先选一个所有者，再在 system.toml 中分配独立控制器。I²C 用未移位地址，CAN 用发送 ID，接收权限须覆盖硬件过滤器。不会自动放开 Flash、看门狗写权限或媒体写入。
* `--hse-hz`、`--hse-mode`、`--vdd-min-mv`、`--ldo` 等选项与增量导入一致。只有核实供电条件后才可确认。H743 导入会对照 APB3/4 和 AHB 域的已列频率。时钟来源缺失时须另行复核，不能把仅有的派生频率直接写成 PLL。选用 `--keep-clock` 会保留新模板的默认时钟，不同时启用基于其他时钟计算的定时器。
* `assess` 解析 IOC 时分别试配两个模板。成功表示可生成当前**选中子集**的配置，未启用实例、未映射 IP、时钟假设和注释需独立审查。原工程可能依赖其他 OS、中间件、回调、DMA 缓冲区和时限，命令不会移植这些应用代码。传入实际工程目录会复核配置及现有制品。只有真实目标制品复算匹配时才输出相应的 artifact PASS。实板覆盖另按镜像和试验条件核对。
* 新建时预览不写文件。项目将所选 IOC 原文保存到 `cubemx/board.ioc`，以 `.ss/ioc/` 内的版本快照建立三方合并基线。下次用 `ss import-ioc <文件> Demo --json` 预览。跨设备迁移时应保留基线和两份主配置。不要向公开仓库提交含个人信息的 IOC。

[本地样本汇总](../tests/engineering/ioc-library.json)只记录分组。共 29 份文件，22 份匹配已安装适配器。使用明列假设后，21 份时钟派生成功，1 份缺少时钟源，22 份可建未激活外设的 Standard 模板，其中 18 份也可建 Protected 模板。假设仅用于离线试算。其余 7 份当时只匹配本机 CubeMX 目录。历史工程的业务代码、FATFS、FREERTOS 和 MEMORYMAP 不纳入自动移植。七个合成的带设备工程另见[实测 ARM 构建](../tests/engineering/ioc-start.json)。

## 同步 DAC

- F405/F407 使用 `DAC`，G474 和 H743 使用 `DAC1`。外部引脚 PA4、PA5 对应通道 1、2。G474 的 DAC2 另有 PA6 单通道，DAC3/4 各有两路片内通道。当前 F103 适配的 8/B 密度没有此项。输出由应用明确启用，默认初值为零，配对操作一次写入双通道数据寄存器。
- 参数 `internal_mask` 与 `unbuffered_mask` 按通道 1、2 使用位 0、1。G4/H7 支持片内通道，不分配 GPIO 时自动采用片内无缓冲模式。片内和外部同时输出时需要缓冲。G4 的 HFSEL 按实际 AHB 频率选择，参见 [RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=756) 和 [RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=1046)。共用的 TIM6/7 中断不由同步 DAC 使用。
- `initial1`、`initial2` 和写入值为 0 至 4095，未启用通道不填初值。授权使用 `write`，端点范围 1 至 2。调用 `ss_driver_dac_write` 或 Rust 句柄 `.dac()` 设置单路，`ss_driver_dac_write_pair` 或 `.dac_pair()` 同时设置两路。双路系统调用仅在存在双路实例时生成，分别核对两个写权限。
- `reset_on_stop=1` 要求权限检查和独占，应用停止时写回初值并检查保持寄存器。默认保持原输出。写入完成仅表示数字码已提交。模拟稳定时间、电路安全状态、精度及外部负载由集成方核实。本轮不包含 DAC DMA、定时器触发、波形生成和自动校准。

G474 片内双路示例，以下两段分别放在 `hardware.toml` 和应用的 `permissions` 中。

```toml
[[devices]]
name = "DAC3"
settings = { init=1, internal_mask=3, initial1=128, initial2=256, reset_on_stop=1 }
```

```toml
permissions = [{device="DAC3", rights=["write"], first=1, last=2, exclusive=true}]
```

## 串口流控、RS-485 与 LIN

另见 [单线半双工](STM32_BUSES.md#uart-单线半双工experimental)，复用现有 C/Rust 调用。

- 使用 `hw_flow` 选择 RTS=1、CTS=2、两者=3。还要在 pins 中分配对应引脚。需要 RTS 时启用 RX，CTS 时启用 TX。F1/F4 的 UART4、UART5 不支持硬件流控。能用的引脚以当前封装的 `ss catalog` 输出为准。
- G474、H743 的硬件驱动使能用 `rs485=1` 表示高有效，2 表示低有效。DE 与 RTS 共用复用引脚，配置中使用 `USART2_RTS` 等规范信号。IOC 的 `USART2_DE` 自动转换并选择 DE。按实际收发器设置 `de_assert` 和 `de_release`，取 0 至 31 个过采样周期。不能同时启用流控。使用 DMA 时仍按原路径配置槽位和超时。参见 [RM0440 四线串口和驱动使能](https://www.st.com/resource/en/reference_manual/dm00355726.pdf#page=1741)。
- F103/F407 可配置 `tx_complete=1`，由应用授权的 GPIO 控制外部收发器。等待使用 `ss_driver_uart_tx_complete_try` 或 `.uart_tx_complete_try()`。新串口模式也提供这个接口，成功表示本地移位寄存器完成并且数据寄存器空。DE 释放延迟和远端接收另行处理。应用应选择有限超时，在 `WOULD_BLOCK` 返回时让出执行。
- `lin=10` 或 11 选择硬件 Break 检测阈值。建议初次试用 19200 波特、8N1、16 倍过采样、轮询双向，禁止和流控、DE、RX IRQ、DMA 同时使用。发送端调用 `ss_driver_uart_lin_send_break_try` 或 `.lin_send_break_try()` 提交一次 Break，接收端调用 `ss_driver_uart_lin_take_break_try` 或 `.lin_take_break_try()` 消费一次硬件锁存标志。标志可能合并，不会读取数据寄存器。同步字、受保护标识符、校验和与网络调度仍由应用提供。参见 [RM0008 的 SR](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=818) 和 [RM0433 的 LIN 模式](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=2045)。
- 新模式要求独占授权。只读不能发送 Break，只写不能取接收标志。停止应用时撤销已有 DMA 和 IRQ 服务，复位该串口，重启应用时先恢复串口，后恢复接收服务。停止可能截断一帧，外部对端由协议重新同步。使用 HAL/LL 轮询桥时不能静默忽略这些参数。

## 片内非易失数据

[片内 Flash 使用说明](INTERNAL_FLASH.md)覆盖四种编程单位、维护和独立 Bank 方式。仅 Standard 选择了分区、供电和独占授权才包含写驱动。提供布局查询、单字读取、提交擦除或编程及分步回读。没有选项字节、全片擦除、保护修改和固件自更新接口。Protected、真实断电恢复及寿命评估不在本次支持范围内。

## QUADSPI 与外部 NOR

[只读入门工程](../examples/serial_nor)按 75 个 G4、23 个 H7 的引脚表生成。可以选择芯片或从 IOC 导入。普通模式提供识别，具名服务负责分步读写与撤销，详见[权限、时序和取消边界](STORAGE.md#quadspi-具名服务与普通识别)。`ss stm32 inspect` 合并 G4 CubeMX 的 QUADSPI1 与设备头的 QUADSPI，使用控制寄存器基址，避免错用映射窗口地址。缺少 IO0 的小封装可以识别控制器，`route` 为空。[本地生成检查](../tests/engineering/port-quad-10d.json)将 G4 和 H7 的寄存器、门控、复位、FIFO 深度和 IRQ 一同核对。中间描述中的中断号不意味着运行时默认开中断。

## 批量存储

具名卡一次 1 至 4 块，H743 可选 SDMMC1、SDMMC2 单缓冲 IDMA，支持[两个独立具名实例](STORAGE.md#h7-双卡)。参阅[范围、缓存与停止](STORAGE.md#连续扇区与-h743-内部-dma)。可选[四线 SD 卡](STORAGE.md#四线-sd-卡)，新路径待实板。IDMA 支持[识别后切换至最高 25 MHz 的静态数据时钟](STORAGE.md#sdmmc1-识别与传输分频)。双缓冲、UHS 及其他存储 IP 留待适配。

## 低功耗定时器

以 G474、LSI 标称 32 kHz、1 kHz 系统 tick 为例。先在时钟树指定 LPTIM1 时钟，再添加内部计数实例。无需 GPIO。

```toml
[[devices]]
name = "LPTIM1"
irq = 49
settings = { init=1, prescaler=8, counts=320 }
```

在所有者应用的设备授权中加入 `{device="LPTIM1",first=0,last=0,rights=["read","write"],exclusive=true}`，使用通知的线程设 `notify=true`。分频必须是 1..128 的二次幂。此例名义周期为 320 × 8 / 32000 秒，即 80 ms。计数开始前还需异步同步 ARR。租期从请求开始计算，必须给启动、时钟偏差与调度留够余量。

- C 调用 `ss_driver_lptim_start(SS_DEVICE_LPTIM1, 0u, SS_LPTIM_NOTIFY, 400u)`。Rust 使用生成的设备句柄调用 `.lptim_start(0, ss::driver::LPTIM_NOTIFY, 400)`。0 沿用静态 counts，也可显式传 2..65536。每实例每 tick 至多启动一次。
- 标志位 0 置位表示周期模式，最低计数由驱动按输入频率、预分频及系统 tick 计算。标志位 1 表示用线程通知位 30 提示完成或错误。线程可能还有其他通知，请统一分派。到期以 `lptim_take` 为准。没有事件时返回 WOULD_BLOCK。成功后返回累计中断事件数并清空，硬件可能合并事件。超时终态优先于未取事件。
- `lptim_sample` 返回输入 Hz、分频、周期模式最低计数、默认计数、阶段、请求计数、当前计数和未取事件数。阶段 0..4 依次为空闲、装载、运行、待取终态、隔离。不稳定的异步计数读取可重试。仅请求线程可取结果和取消。退出、超时与撤销均按[时钟手册](STM32_CLOCKS.md#内部低功耗定时器)停止单个设备。无法确认静止时禁止复用。

[可编译的双语言样例](../tests/engineering/lptim_build.py)包含长于租期的测试计数，测试编译和边界，不代表实板事件成功。[ARM 制品](../tests/engineering/lptim-build.json)与 [IOC 创建和复导](../tests/engineering/lptim-ioc.json)分别留证。

### G474 和 H743 的 LPUART1

LPUART 使用同一组 ss_driver_uart 接口、独立的分频规则和板级时钟选择。SSStudio 中按封装选 TX/RX 和可用流控引脚。G474 可用 DMA1/2 与 DMAMUX 请求 34/35，H743 可选轮询、RX 中断或 [BDMA](STM32_BUSES.md#h743-的-bdma) 收发及循环接收。详见[时钟和波特率](STM32_CLOCKS.md#lpuart1-和低波特率)。Standard 还可以选本地 HAL 或 LL 轮询接口，分别用 HAL UART 和 LL LPUART 头文件。两种后端都保持平台初始化和静态所有权。

[交叉构建和拒绝用例](../tests/engineering/lpuart-build.json)包括 G474 LSE、H743 预分频、环形 DMA、IDLE、厂商轮询和 H743 SPI6 的默认时钟回归。没有测量实际波特率，也没有使用开发板。

## H743 DMA2D 与片内画面

此预览实现可在 H743 的 AXI SRAM 上做 RGB565 矩形填充及不重叠复制。使用同一 `ss_driver_bus_poll_try` / `ss_driver_bus_cancel` 票据接口。单行写入 1–24 个像素和读回 1–32 个像素由 CPU 复制，每次维护至多三个完整缓存行。未实现 LTDC 扫描输出、外部显存、格式转换、CLUT 和混合。像素为小端，不依赖 [ES0392 §2.2.29](https://www.st.com/resource/en/errata_sheet/es0392-stm32h742xig-stm32h743xig-stm32h750xb-stm32h753xi-device-errata-stmicroelectronics.pdf) 指出的字节交换功能。寄存器见 [RM0433 的 Chrom-ART 章节](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)。

```toml
# hardware.toml，使用主 RAM，不选 DTCM，无须 IRQ、DMA Stream 或引脚
[[devices]]
name = "DMA2D"
settings = { init = 1, width = 320, height = 240 }
```

```toml
# system.toml，加入所有者的 permissions，要求周期节拍和授权检查
permissions = [
  {device="DMA2D",first=0,last=0,rights=["read","write","dma"],exclusive=true}
]
```

- 预留宽 × 高 × 2 字节内核私有空间，上例为 153,600 B。边长 1–1024 像素，容量为 32 B 倍数且不超过 256 KiB，还须放得下内核及应用。ELF 验证检查 `ss_raster_surface` 长度、AXI 可达性、对齐、与 MSP 和其他 DMA 缓冲区的分离。Standard 平坦内存下用户须自律，不能依赖硬件隔离。
- 冷启动，不继承活动 DMA 或脏缓存。用栈上清零的 `SsDma2dRequest` 设置坐标、大小与颜色，首次使用 `SS_DMA2D_FILL` 填充整个区域。调用 `ss_driver_dma2d_start`，超时 1 至 tick_hz，成功取得 generation。轮询返回 SS_WOULD_BLOCK 时让出执行机会。完成后才可读写。READ 的结果通过 SsDriverPacket 返回，小端两字节一像素。Rust 对应 `ss::driver::{Device, Dma2dCommand, Dma2dRequest}`。
- 整面初始化成功前、取消后及应用重启后，局部操作返回状态错误。线程结束仅撤销本线程票据，画面按应用持有。无法确认停止时保留隔离，禁止直接复用。取消不承诺回滚已经写入的像素。时间预算限制应用的 CPU，不保证 DMA 对 AXI 总线的干扰上界。
- [离线用例](../tests/engineering/raster_build.py)及 [寄存器模型](../platform/stm32/src/bus/raster/tests.rs) 分别检查配置、制品与读写序列。实机须用缓存开关对照图案、交错读写、满屏传输中重启和总线竞争观察，当前为 Experimental。
