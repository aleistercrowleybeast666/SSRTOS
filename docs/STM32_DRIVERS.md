# STM32 驱动重构与迁移边界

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
| P0 SDIO / SDMMC / QSPI | 只读与具名异步服务子集 | 全事务撤销、在途写和复用，按实验范围报告 |
| P1 | 少量 DAC、USB、SDRAM 辅助及 Flash 读取 | 高级定时器、串口特殊模式、真实 FatFs、多块、CDC、外存、擦写与低功耗 |
| P2 | 尚无通用驱动 | Ethernet、DCMI、I²S、SAI、USB Host、LTDC、DMA2D、HRTIM |

旧 Standard 允许显式选择应用侧厂商编译单元，未提供等价的控制器后端。禁止把词法提取的 HAL 函数视作兼容调用成功，或把旧实测范围外推到新实例。

## 调用与生成边界

1. 上层使用统一 C/Rust API。配置编译时解析逻辑名、物理拥有者、方向与端点。运行时从活动线程取身份。按实例保存事务状态和代次，完成、取消和故障均需处理硬件请求。无法证明空闲时隔离。
2. 芯片适配分成 IP 版本与实例描述，按版本共享寄存器协议。仅选中的静态描述进入映像。地址、IRQ、门控、复位、DMA、AF、时钟域和内存属性由可信平台资料提供。用户输入不得直接生成任意特权 MMIO。
3. 工具读取本地 CubeMX、CMSIS、SVD、IOC 及包声明，提取来源、版本、摘要与许可。修正层单独维护。资料不全时保留未决项，禁止猜测 W1C、FIFO 或读副作用。生成目录与人工源码分开，拒绝静默覆盖。
4. Native、LL、HAL 共享唯一所有权。普通应用只接触授权端点。厂商调用须通过已建模入口。HAL 默认时基、异常、RCC 与 NVIC 不可夺取 OS 所有权。Protected 缺少撤销、预算、缓存或隔离路径时拒绝对应配置。
5. 目录识别、生成可检查的描述、链接可执行固件、实物功能和 Protected 条件分别记录。厂商包、用户工程和个人路径不随 MIT 发布。
