# 已知边界

- [当前矩阵](acceptance/MATRIX.md)按声明的能力判定。逐项状态、影响、原因、复验和使用限制见[工程报告](acceptance/ENGINEERING.md)。[历史验收](acceptance/README.md)的结论只用于当时的修订。旧保证研究保留原始条件，仅用于追溯。[应用管理](PROTECTED.md)已从已接入的设备、DMA、服务、端口与锁取状态，检查失败时阻止复用。未建模外设、挂死总线、外部副作用和独立故障覆盖仍需逐设备论证。暂停不会自动撤销已发动作。
- F407 本轮[两次不停核 ADC 采集](../tests/acceptance/validation/adc-incidents.json)仍未获得有效结果。停核读取的成功记录只覆盖该观测方式。H743 [长测回退](SOAK.md)保留，三板[约半小时快照](acceptance/TRACEABILITY.md)没有关闭长测问题。
- [外设恢复](acceptance/DEVICE_RECOVERY.md)已覆盖三板独占内部定时器和静默回环，以及 H743 开 D-cache 的 USART2 TX DMA。GPIO 覆盖静态授权和停止时不隐式写寄存器。外部 UART、CAN、独立通用 SPI/I²C 对端及实卡仍无成功记录。D07 的 9 个格式差异已修复。[覆盖和复杂度](acceptance/QUALITY.md)的统计口径只适用于列出的输入。
- [本轮 F407 ADC 记录](../tests/acceptance/validation/device-observations.json)在未提交的第 549 轮拒收两次同一暂停时的读取。另一次不停核读取 23 个字有 20 个相同，表头也损坏。停核下三组完整提交分别推进 16、17、16 轮，在线采集仍为 UNKNOWN。
- [F407 的 D17](acceptance/F407.md) 两次 ADC 运行中读回因错误字段被拒绝，其中一次有重复表头。原因未知。完整复读独立列出。复现时须固定 ELF，区分运行中读取和暂停后读取，若完整记录再现错误则暂停沿用该通过结论。
- 历史[换目录重建](acceptance/FUNCTIONS.md#f44)时原始命令文件包含绝对路径。八个 ELF 一致，原始命令摘要不一致。当前 D01 比较规范化命令、工具、有效输入及最终制品，历史记录保留。旧版[源码复核](acceptance/SOURCE.md)还列出 27 个超出复杂度参考值的移植与 SDK 函数和未完成的独立审查。
- [驱动包](DRIVER_PACKAGES.md)的权限约束不代替源代码审查。普通 `sources` 的来源、Standard 的特权代码和任何绕过平台接口的扩展须由集成方评估。
- G474RCT6 按 [ST 标称 256 KiB](https://www.st.com/en/microcontrollers-microprocessors/stm32g474rc.html) 定容。读到 512 KiB 仅作为观测信息，不阻塞 RC 验收，也不授予使用额外容量的权限。台架当前仅编程前 128 KiB，这一限制来自烧录布局，独立于容量读数。
- 已经接入三块有线开发板。实测仅适用于已归档的板卡、固件和工作条件，不能推断整机时限、外设电气可靠性或其他板型的行为。
- [应用端口](RECORD_PORTS.md)支持标量、字节流和定长记录。受控共享由内核持有槽并受检复制，未向不同应用直接映射可写指针。广播不对已提交读者回滚，应用须检查各目的端结果。固定块的[零拷贝交接](BLOCKS.md)仅用于应用内的可信线程。内核能检查句柄，无法阻止 C 继续解引用旧指针。
- [预算](TIME_PROTECTION.md)在三个 P0 物理配置上使用 TIM5。计费与比较触发已有实测，PRIMASK、异常排队、外设与存储等待及调度开销仍缺硬件上界。没有无条件的 T+Δ 数值。Protected 可用性按目标和配置检查。
- [精简异常栈](FOOTPRINT.md)只用于符合裁剪条件的工程。栈底标记和水位采样无法穷举异常嵌套，不能单凭示例数值给其他程序配栈。
- [1 kHz 闭环](CONTROL_LOOP.md)的反馈对象是软件模型。SSJ1 的采集区间不含首次分派前的等待，DWT 在睡眠时可能暂停。未接传感器和负载。
- [服务联测](SERVICES.md)使用内存命令、IPv4/UDP 回环和 FAT16 内存盘。固件接收器只校验候选镜像，尚未集成掉电恢复、写入实际分区、启动切换或回滚。
- [实时性检查](REALTIME.md)中的执行时间上界和最低频率仍需外部论证。[指令路径](JOB_PATHS.md)覆盖限定的用户代码，[任务采样](JOB_MEASUREMENTS.md)未跨节拍或再分派。两项都没有给出全系统 WCET。
- [H743 首轮长测有一次计数回退](SOAK.md)。未记录复位来源，原因未知。[独立复测](ENDURANCE.md)与原始时长分开。调试器偶发报告 M7 错误暂停并超时。跨发布的 RAM 读取被拒绝，重试条件见[台架](../tests/hardware/README.md)。
- F407 和 H743 的 UART 发送端已提交数据，主机未收到预期帧。G474 未动 ESP32-S3 固件。CAN 和 FDCAN 使用内部回环。真实外部链路、F103 板卡和外接 SD 卡没有实板结论。定时器引脚波形和模拟精度归板级集成。
- Cortex-M 的部分型号借用指令兼容的模拟平台。[架构检查](ARCHITECTURE_TIMING.md)和中断实验覆盖了 Cortex-R 和 RISC-V 的所列配置，不能外推到完整板级支持或多核一致性。
