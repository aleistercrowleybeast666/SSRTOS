# 授权台架流程

**先检查现有启动布局。** STM32 参考镜像从 `0x08000000` 写入。使用板载升级程序的目标不能直接套用这些烧录步骤。先核对[保留区域](../../docs/SAFETY_MANUAL.md#已有启动程序的板卡)和[实际型号](../../docs/KNOWN_ISSUES.md)。归档名 `g474rc` 指构建配置，当前这块参考板为 RET6。

runner.py 默认只打印计划，绝不自动发现或写入芯片。先目视确认型号、容量、电源、共地、BOOT、NRST、SWD、探针序号、板卡标识和 UART 连线。与用户确认目标和外设后才可加 --execute、--confirm MCU@board 和 --probe 序号。串口监控改用 --port COMn，支持 --seconds 和 --expect。debug 启动本地 OpenOCD 并复位暂停，GDB 客户端命令见预演输出。无安全选项或读保护操作。

```powershell
ss build tests/hardware/f407
python tests/hardware/runner.py flash tests/hardware/f407
python tests/hardware/runner.py debug tests/hardware/f407
python tests/hardware/runner.py monitor tests/hardware/f407
```

F407 工程只描述 HSI、PA2 TX、PA3 RX、115200 8N1 与 USART2_TX DMA，未确认时不可烧录。仅供 QEMU 的仿真镜像不可烧到硬件。验收顺序为只读识别与时钟、UART、线程抢占、FPU、IPC、MPU、时间预算、应用恢复、设备权限、隔离故障注入、周期测量与长稳运行。缺少回环和测量器件时保留未测项。F103 去掉 FPU，G474 增加 DMAMUX，H743 增加 Cache 和 RAM 域可达性。

`python tests/hardware/runner.py cycles examples/benchmark` 复核普通 ELF，输出暂停、读取和恢复计划，不默认连接探针。仅经确认的隔离台架可使用 `--execute --confirm MCU@board --probe 序列号`。这会临时暂停已经运行相同固件的 CPU，影响时钟、看门狗和外设时序。真实样本只在 Flash 各段逐字节一致且计数器有效时输出。参见 [DWT 周期采样](../../examples/benchmark/README.md)。

## CMSIS-DAP v2 的无引脚实测

`python tests/hardware/prepare.py f407ve boot` 在 target/boards/f407ve-boot 生成单线程项目。将 boot 换为 core 生成双线程抢占与 IPC 压力项目。两种测试均先用 ss build、ss verify、ss test、ss verify --simulation。实际烧录只读取普通 build 目录。H743 采用 HSI64 和 AXI SRAM，关闭数据缓存便于 SWD 采样。F407 使用 HSI16。两者都不配置 GPIO、串口、外部时钟或无线模块。

`python tests/hardware/runner.py identify target/boards/f407ve-boot --adapter cmsis-dap` 预演连接。只在获准的隔离台架上指定 `--probe 序号 --confirm STM32F407VET6@SWD-HSI --execute`。identify 使用 [OpenOCD mem_ap](https://openocd.org/doc/html/CPU-Configuration.html) 读取 CPU、DBGMCU 和芯片密度，不复位。flash 会复位、停止、核对当前读保护和写保护、[擦写镜像涉及的扇区并校验](https://openocd.org/doc/html/Flash-Commands.html)，再复位运行。被擦扇区内未包含在镜像中的原有字节同样会丢失。禁止在存在需保留内容的板上直接使用。没有解除保护、选项字节编程或整片擦除流程。

observe 以普通固件 ELF 为依据，对照 Flash 所有有内容的装载段，再从符号表解析相应用例的 RAM 状态。两组快照各采多次，丢弃跨越提交的读数。实际间隔含主机和 SWD 开销。H743 的 CPU 与封装、存储容量参见 [RM0433](https://www.st.com/resource/en/reference_manual/dm00314099-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=561)，F407 参见 [DS8626](https://www.st.com/resource/en/datasheet/stm32f407ve.pdf)。F407 的 WFI 期间实测外设读数可能无效，因此在线读取只报告原始 RCC 值，hsi_field 为 null。保护位只在停核后作为写入依据。实际烧入的 ELF 和日志保存在本机 target/bench，去除探针序号的结果存放在 [results](results)。

### G474RC 和短暂停核模式

`python tests/hardware/prepare.py g474rc core` 按 [STM32G474RC](https://www.st.com/en/microcontrollers-microprocessors/stm32g474rc.html) 的 256 KiB 生成。本台架读到 512 KiB，未据此扩大容量。实际编程区间还限制在前 128 KiB。烧录先核对内核和系列，复位停核后再读取容量和保护状态。原固件或 SSRTOS 进入 WFI 时，G4 的在线 Flash 与容量寄存器可能读成 0。此时只读 identify 可能失败。授权后，observe 可加 `--halt-check`，短暂停核复核密度、Flash、系统时钟选择和异常状态。初版恢复执行后在线采样，后发现 F407 休眠时长记录会混入旧值。现改为分别停核取两次快照，两次之间恢复运行，结果带 halted_for_snapshots 字段。它影响原运行时序，不用于无扰动测量。普通 observe 继续使用在线只读方式。

### 更换 G474 时的离线准备

历史 G474 实物为 RET6，部分测试使用 RCT6 的限容工程。新板先核对芯片丝印、封装、启动区、探针和允许操作的范围。不要沿用旧探针标识。对于 LQFP64 的 RET6，以下命令只生成、编译和复核计费工程，最后一行只检查离线计划。首次使用请在干净的工作目录中执行。

```powershell
python tests/hardware/prepare.py g474re quota
ss build target/boards/g474re-quota
ss verify target/boards/g474re-quota
python tests/hardware/accept.py g474re quota
```

`g474re` 单独支持 `memory`、`timing`、`quota`、`access`、`recovery`、`lifecycle`、`records` 七种 Protected 台架配置。只用 16 MHz HSI、500 Hz 节拍、96 KiB 主 SRAM 和内部 Flash 前 128 KiB，不分配外部引脚。TIM5 CH1 为专用预算时钟。部分场景会主动触发异常或用尽预算，只用于隔离台架。RE 的观察必须使用对应型号、容量和镜像，独立存档。历史三板基线保留原定义。对于 RCT6 应选 `g474rc`。其他型号先用[选型表](../../docs/PROTECTED_PORTS.md)和无引脚起步模板，另核对板级适配。

### F407 OLED 关屏

`python tests/hardware/prepare.py f407ve oled` 生成 [PB10/PB11 AF4](https://www.st.com/resource/en/datasheet/stm32f407ve.pdf#page=65) 开漏配置。普通固件启动等待 100 tick，尝试一次写 7 位地址 0x3C、控制字 00、[SSD1306 关屏 AE](https://buydisplay.com/download/ic/SSD1306.pdf#page=39)。无显示初始化或亮屏操作。仅在确认接线、外部上拉及独占总线后使用。使用 build、verify、flash、observe --halt-check 流程。代理仿真不模拟此设备。

第一次实板运行返回 SS_TIMEOUT，SR2 BUSY 置位，PB11 弱上拉仍为低。诊断时保留 SWD 和时钟引脚，对其余候选线做输入采样，仅在 PB10/PB11 开漏操作。一个 SCL 脉冲后 SDA 释放，生成 STOP 并重启同一固件，得到 [关屏应答](results/f407ve-oled-after-clear.json)。驱动新增默认关闭的 [UM10204 §3.1.16 总线恢复](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=19)，当 bus_clear=1 且传输前 BUSY 时，检查开漏、最多给出九个 SCL 脉冲、发送 STOP 并恢复外设。寄存器模型检查卡线、超时和晚到的 NACK。[新驱动实板复测](results/f407ve-oled.json) 时总线已正常，没有人为制造卡线。应答和 BUSY 清零不等同于目视检查。

### 鹿小班 H743ZI 外置 Flash

`python tests/hardware/prepare.py h743zi qspi` 用于 [鹿小班资料页](https://www.xinlucity.com/?s=resourcedetail%2Findex%2Fid%2F43.html) 的 LXB743ZI-P1。查阅资料包 LXB743ZI-P1原理图.pdf，U6 标注 [W25Q64JVSSIQ](https://www.winbond.com/hq/product/code-storage-flash/qspi-nor/w25q-jv/?__locale=ja&partNo=W25Q64JVSSIQ)。本次下载包 SHA-256 为 `eb721fa0b969782f7f2656f4d5ca2de89e3fbfb1dd0b2372c3a87d1389f6aa90`。未将第三方资料打包进 SDK。

按 [ST 数据手册 AF 表](https://www.st.com/resource/en/datasheet/stm32h743zi.pdf#page=95) 配置 PG6/NCS AF10、PF10/CLK AF9、PF8/IO0 AF10、PF9/IO1 AF10、PF7/IO2 AF9、PF6/IO3 AF9。使用 [QUADSPI 间接读取](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=883)。普通固件配置 HSI64，分频 64，单线 SDR。代理仿真不能验证外置硬件。

[实测记录](results/h743zi-qspi.json) 给出三次相同的 JEDEC ID EF 40 17、参数表签名 SFDP、基本参数表起始 0x80 和密度 0x03ffffff。线性编码为 67,108,864 bit，换算 8 MiB，与 ID 和图纸一致。ID 不区分全部封装和批次。没有发送写使能、编程、擦除、状态寄存器修改或用户区读取指令。

### 三板 DWT

对 `f407ve`、`g474rc` 和 `h743zi` 分别运行 `python tests/hardware/prepare.py 板名 benchmark`。只用主 SRAM，关闭 D-cache，Flash 统一为前 128 KiB，四个应用各分配 8 KiB Flash。执行 build、verify、test、verify --simulation 后，通过已授权的 CMSIS-DAP 运行普通固件。用 `cycles` 替代 `observe`，采集会短暂停核。仅对照相同应用 ELF 的本地符号读取标记，只有应用完成且全部样本填满才记录 PASS。归档命令为 `python tests/hardware/record.py 板名-benchmark --observation cycles`。详见[周期报告](../../docs/PERFORMANCE_HARDWARE.md)。

### 两线程定时与抢占

`latency` 是 Standard、无 MPU 的内部测量，不分配引脚。只有此台架程序读取平台既有 SysTick 的 RVR 和 CVR，不改时钟配置。见[测量口径](../../docs/LATENCY.md)。使用相应 board 运行 prepare、build、verify、test 和 verify --simulation。硬件运行走 `accept.py 板名 latency`，受授权执行时按上文指定适配器序号和 MCU。首次基线归档使用 `--baseline`，同板不能重复覆盖。正式对照保留默认 cycles 后缀。仿真只核对通知和唤醒行为，不使用仿真时间。

### M4F 与 M7 隔离台架

`python tests/hardware/prepare.py f407ve memory` 等命令用 [guard 独立源码](stand/guard) 和相应配置生成专用开发镜像，分别使用 memory、device、recovery、timing。复用示例的分区和预算契约，将 Flash 限制在前 128 KiB。此处包含主动制造的异常或故意不让出 CPU 的任务，只供隔离台架。示例本身的普通构建仍保持原有行为。上述四个测试不分配输出引脚。第五个 `access` 直接使用[通信权限示例](../../examples/protected_access)，按目标选择芯片和分区，不添加新引脚。`accept.py` 在烧录后预留 3.25 秒等待完整 25 轮，F407 和 G474 采用 `--halt-check`。H743 [通信与停止后进度记录](results/h743zi-access.json) 使用不停核采样，`--seconds 3.27`。

历史三板基线的板名为 `f407ve`、`g474rc`、`h743zi`。前两者使用 16 MHz HSI，后者使用 64 MHz HSI。每秒 500 个节拍。M4F 的主 SRAM 起点为 0x20000000，H743 的 AXI SRAM 起点为 0x24000000。H743 的 AN500 模拟机使用 0x20000000。G474 的多应用场景按 96 KiB 重排，内存用例中的用户栈为 4096 B，栈底保护区 32 B。

三个设备测试均不分配 PWM 引脚。读取计数器的目标分别为 F407 的 TIM2_CNT 0x40000024、G474 的 TIM1_CNT 0x40012C24 和 H743 的 TIM1_CNT 0x40010024。监督者和主机分别核对地址。G474 和 H743 的代理机没有对应的 TIM1，设备测试的仿真会返回 SS512。

执行 ss build 目录 和 ss verify 目录。可仿真用例另执行 ss test 目录 和 ss verify 目录 --simulation。按前述步骤 flash、observe。只允许核对成功的 .ss/build，禁止烧写仿真输出。采集时核对镜像报告摘要、监督应用 ELF 和符号位置，解码独立分区中的故障记录及跨周期进度。

|用例|F407VE 实测观察|
|---|---|
|[memory](results/f407ve-memory.json)|读内核和其他应用的 SRAM 产生 MemManage。Rust 边界检查触发 UsageFault，栈边界异常未信任不完整的 PC。监督线程确认四个应用停机，独立心跳继续|
|[device](results/f407ve-device.json)|无权限驱动调用被拒绝，直接读 TIM2_CNT 时捕获地址 0x40000024，保留权限的另一应用继续发布|
|[recovery](results/f407ve-recovery.json)|持锁和未消费队列时发生 UsageFault，重新初始化私有数据，两次重启后第三次故障停止，已撤销上代输出|
|[timing](results/f407ve-timing.json)|第 6 tick 耗尽线程预算，第 12 tick 耗尽应用预算。保留现场、重做、重启及停止均由监督应用检查。这些是软件预算事件|
|[access](results/f407ve-access.json)|两个应用各自的 0 号端口投递到不同队列。四轮确认 36 次权限拒绝，第五轮一个应用停止。另一应用队列和共享 State 的值、序号与代数持续正确|

### G474 与 H743 内部 CAN FD

`python tests/hardware/prepare.py g474rc fdcan` 或 `h743zi fdcan`。仅普通 build、verify 和对应的实际台架步骤。无外部 CAN 引脚，使用 FDCAN1 内部回环和 TIM1 计数。每轮一帧经典 CAN 及 16 种 CAN FD 合法长度，拒绝 9 字节请求和另一个未授权 ID。检查接收长度、内容及未使用尾部清零。[G474 记录](results/g474rc-fdcan.json)和[H743 记录](results/h743zi-fdcan.json)均不覆盖外部收发器、实际波特率与仲裁。

H743 曾出现 AP0 的 CPUID 和密度均读为 0 的情况，烧录因此中止。台架供电曾短暂中断，恢复后工作正常。现有记录不能把异常唯一归因于睡眠或供电。本次经 AP2 再次读出同一 DBGMCU ID 后，按本机 OpenOCD stm32h7x.cfg 的 D1、D3 调试时钟及睡眠调试设置恢复 AP0，重新通过 CPU、密度、保护状态和镜像核验。该临时调试状态可能改变功耗，未修改选项字节。普通 identify 不主动设置该状态。

### DMA、串口与经典 CAN

- `prepare.py f407ve bxcan` 用 PB8 AF9 作为 CAN1_RX。保持 TX 未分配，使用静默回环、TIM2 和一条允许的标准 ID。最初未分配 RX，INAK 保持 1，启动报 0x801。按 [RM0090 的 INRQ 与 INAK 定义](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=1102)，同步需连续 11 个隐性位。本板 PB8 读为高，接入后 INAK 清零。[复测](results/f407ve-bxcan.json) 观察到 606 帧增量、载荷匹配、空队列和权限检查。不覆盖外部总线。
- `prepare.py f407ve uart` 和 `prepare.py h743zi uart` 只在 PA9/PA10 的 USART1 上发送 200 次 115200 8N1 短句。可在 observe 时指定同一探针的 `--port`。主机不开启流控且不发送字节。连续提交只说明外设接受写入。两次台架的 [F407](results/f407ve-uart.json) 和 [H743](results/h743zi-uart.json) 在两秒窗口内都未收到字节，serial_verified 为 false。需要核对虚拟串口连线。没有借用 G474 上的其他串口设备。
- `prepare.py 板名 dma` 在三个型号上都使用 USART2 发送寄存器，不配置引脚。每轮依次检查 1 tick 超时、立即重复提交被拒、用户缓冲可改、内核通知及完成消费一次，再以 20 tick 上限完成相同长度的事务。观察区为 64 字节对齐载荷，H743 开启 I/D-cache，跨两条 D-cache 线检查签名。该结果不能确认引脚电平或外部收到的数据。

F407 首版 DMA 在完成第 25 轮后返回 SS_IO。ISR 处 DMA_HISR 为 0x00310000，包含 TCIF6、HTIF6、FEIF6。[RM0090 的直接模式与欠载行为](https://www.st.com/resource/en/reference_manual/dm00031020-stm32f405-415-stm32f407-417-stm32f427-437-and-stm32f429-439-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=327)允许直接模式的内存到外设请求等待。F407 驱动保留 TEIF 和 DMEIF 失败，单独 FEIF 不结束传输，完成要求 TCIF 和剩余计数为零。该规则不直接外推到其它 DMA 控制器。

暂停处理器会改变超时与完成的先后次序。F407 修正后一次两次快照之间增长 348 轮，第二次快照所在第 452 轮随后报告 43（1 tick 超时期待不符）。这与暂停期间外设继续工作相符，不能单凭快照确定因果。为此复位相同固件后不停核复测。当前 DMA 测试拒绝 `--halt-check`，每组至少要有两条完整的在线记录。读到跨轮提交或尾部更新时丢弃该条，其他签名错误拒绝。最后一组已完成轮次为 [F407 8,940](results/f407ve-dma-live.json)、[G474 40,636](results/g474rc-dma-live.json) 和 [H743 39,953](results/h743zi-dma-live.json)。保留早期带停核标志的短测记录，不能把三次记录合算为无干扰运行。

### 不停核长测

`prepare.py 板名 soak` 复用 core 自检。低优先级线程持续运转，高优先级线程按 tick 唤醒，检查上下文保存、浮点寄存器、队列、通知、事件、互斥量和信号量。使用普通 build、verify，再通过 test 和 verify --simulation 检查仿真镜像。获准后依次 flash、observe（省略 --halt-check）、record。再次采样示意如下。

```powershell
python tests/hardware/soak.py f407ve-soak --probe 探针序号 --confirm STM32F407VET6@SWD-HSI --label checkpoint1 --seconds 3
```

只有添加 `--execute` 才在线取样。脚本比对本地已归档 ELF 的摘要、所有已编程字节、板卡识别、状态地址、异常和计数。它不重新烧录，允许在另一个版本 SDK 开发期间采样。归档依赖原始 target/bench 目录，仓库仅保存脱敏结果。连续性须另行对照 UTC、tick 和轮次，局部进度不能排除两次观察间发生的复位。

### 500 Hz 双任务台架

`python tests/hardware/prepare.py f407ve realtime` 生成双任务时间样例，也可换为 g474rc 或 h743zi。先运行 `ss realtime 目录 --strict --require-latency` 和同一命令加 `--check`。如需上板，依次执行 build、verify、test、verify --simulation，审核板型和供电，使用普通镜像。以下命令保持预演。

```powershell
ss identify target/boards/f407ve-realtime --adapter cmsis-dap
ss flash target/boards/f407ve-realtime --adapter cmsis-dap
ss observe target/boards/f407ve-realtime --adapter cmsis-dap --seconds 3
```

实际连接需指定经过确认的 `--probe`、`--confirm MCU@板名` 和 `--execute`。观测用应用 ELF 中的报告符号，按 40 tick 帧距检查先后两次发布的作业序号、完成标记、时限和预算。仿真终点在第 16 轮，实际固件持续循环。此检查不使用 GPIO，不验证声明的周期成本或外部响应时间。另见[时间契约](../../docs/REALTIME_TARGETS.md)。

### 逐节拍记录

专用工程 `partition` 的三个不主动让出 CPU 的线程在两个应用中运行。F407VE、G474RC 和 H743ZI 均不占用外部引脚，应用刻意超期。运行 `python tests/hardware/prepare.py 板名 partition` 后构建、复核，并按前述受控步骤烧录。标称 500 Hz 下填满 1024 个样本需 2.048 s。应留出启动余量，采集太早时会拒绝不完整记录。`ss cycles 目录 --adapter cmsis-dap` 只预演，实际加上对应确认参数时会短暂停核，读取 SSP1 后恢复。核对目标映像、计费、分派和事件顺序，测量定义见[逐节拍记录](../../docs/DISPATCH.md)。

## 查看 SSD1 快照

`prepare.py f407ve observer` 可生成无串口、无外部引脚的普通系统测试，g474rc 和 h743zi 同样支持。使用 `ss inspect PROJECT --adapter cmsis-dap` 预演，实机另加准确的 `--probe`、`--confirm`、`--execute` 和 `--json`。请使用 ss，完整的字段解码由 Rust 复核器完成。台架脚本只取已核验镜像中指定的 RAM 记录，采集时读取 VTOR、CFSR、Flash 段、发布序号和快照，不改程序或暂停处理器。近 8 条故障中预期 load 占 4 条，peer 的条目必须不可见。见 [调试快照](../../docs/INSPECTION.md)。

## ADC 内部参考

`prepare.py f407ve adc` 同样适用于 `g474rc` 和 `h743zi`。在无外接信号的条件下采集 VREFINT，验证未授权的邻近通道会被拒绝。采用 Standard 的 MPU 版本。优先用不停核的 `observe`，如需暂停读取则保留实际停核标记。对每一阶段保留一批原始值，`python tests/host/bench.py` 复算统计值和计数差。详见[限制及操作](../../docs/ANALOG.md)。

### 长时间观察的中断处理

USB 读取与每 3 或 4 个 tick 提交的报告可能同相。在线读取核心自检时，连续四组各读八遍，组间错开 1 ms。只接受首尾代数相同的已提交报告，每个窗口至少两份，两个窗口必须有进展。固件错误标记始终使本次观察失败。

`python tests/performance/soak_report.py --check` 核对组内与段内进展，并保留[已知中断](../performance/results/soak-gaps.json)。每处中断记录绑定前后两份原始报告的规范化 JSON SHA-256，检查相邻关系和实际回退。上一段在回退前的最后一份记录结束，下一段从回退后的第一份记录起算。原始采样不改写。使用 `--require-continuity` 时，任何回退都会导致非零退出，包括已登记的回退。

## 多用例实板验收

[accept.py](accept.py) 用于已经构建的无外部引脚用例，按一次一个探针执行。需要 Python 3.11 或更高版本，以及本 SDK 的调试版 ss 与 ss-verify。在 SDK 根目录使用 PowerShell，下面默认只核对本地计划，不连接板卡。

```powershell
. .\scripts\env.ps1
cargo build --locked -p ss-cli -p ss-verify
foreach ($case in 'realtime','jobs','frames','blocks','events','adc','timer','partition','observer','boot') {
    python tests/hardware/prepare.py f407ve $case
    if ($LASTEXITCODE) { throw 'fixture preparation failed' }
    ss build "target/boards/f407ve-$case"
    if ($LASTEXITCODE) { throw 'board build failed' }
}
python tests/hardware/accept.py f407ve realtime jobs frames blocks events adc timer partition observer boot
```

可选目标还有 `g474rc` 与 `h743zi`。仅对已隔离负载、有明确烧录授权的板卡，在计划命令后加 `--execute --probe $serial --confirm STM32F407VET6@SWD-HSI`，并按所选目标替换型号和序号。执行会覆盖各镜像占用的内部 Flash 扇区，最后一个镜像会保持运行。boot 用例不初始化外设，每次休眠 5 tick。脚本不会打开 ESP32 连接或初始化 OLED。

执行前重建一份只读对照配置，比较所有输入文件、型号、引脚与 ELF 摘要。实际操作经过 runner.py 的构建复核、探针选择、芯片识别、Flash 校验和保护状态检查。分区跟踪和[周期任务采样](../../docs/JOB_TRACE.md)使用短暂停核读取；运行快照全程不停核并用 ss-verify 再解码。普通进度观测默认不停核，若休眠时取数不可靠，可显式用 `--halt-check` 在两次快照期间暂停。一次观测失败会停止后续用例，`--observe-only` 可复查同一探针上最后一次已验证的单个镜像，无需重烧。

memory、device、recovery、timing、access、lifecycle 使用 Protected。旧版归档保留当时的标签。探针序号和原始调试日志只保存在忽略目录。新记录不得覆盖历史文件。

## 无引脚系统服务

`prepare.py f407ve services` 从 `examples/services` 复制两个应用，使用 128 KiB Flash 范围。`g474rc`、`h743zi` 可用相同参数。按上文分别构建和仿真，离线预演 `python tests/hardware/accept.py f407ve services`。实际运行仍需选定对应探针和型号。使用 `--seconds 4.01 --halt-check` 时，两次读回短暂停核，中间允许正常运行。确认日志覆盖、周期释放、告警位、应用代次和业务进度后再归档。读回字段及结果见[系统服务验收](../../docs/SERVICES.md)。

`telemetry` 使用相同流程。建议观察 5 秒以上以覆盖多个批次。它在 MCU 的 RAM 内创建 FAT16 卷和 UDP 回环，不写入外部存储。`TELEMETRY_REPORT` 只在整批校验成功后提交，读回必须同时匹配批号、记录条数、累计长度和扇区读取数。

`firmware_check` 只在 RAM 内处理一份固定的已签名演示包。按相同步骤核对映像，检查 `UPDATE_REPORT` 的错误、版本、长度、整组耗时和两次心跳。上板时只写入测试工程本身，候选数据不能用于启动。

`service_load` 将同一份候选包验收代码和独立的 250 Hz 周期控制应用分别链接，捕获头 1,024 个节拍的 SSP1 记录。`accept.py` 采集时会短暂停核，一并读取两个应用的状态和已烧录的 LOAD 段，再恢复运行。上板前可运行 `python tests/host/loaded_control.py` 做仿真及只读预演。`python tests/performance/service_load_report.py --check` 从归档复算时钟间隔和滑动平均累计值。

## 独立持续运行复测

`prepare.py h743zi endurance` 使用与 soak 相同的无外接引脚自检，但放入单独目录。按上文完成普通构建、仿真和复核，再用 `accept.py h743zi endurance` 查看预演计划。该用例只能单独启动，不支持 `--halt-check`，禁止覆盖已有的首组记录。后续用 `soak.py h743zi-endurance` 加不同的 `--label` 读回同一份已校验镜像。任何实际连接均须使用上文的探针、板型和执行参数。

至少两组有效记录后，运行 `python tests/performance/endurance.py`，再运行 `python tests/performance/board_report.py` 更新报告。加 `--check` 只复核，不改动文件。`endurance.py --check --hours 12` 同时要求严格连续性和足够的观测时长。请保留所有历史记录，故障后的新镜像不能补足旧试验的时长。

### 读取失败

H743 上一次短暂的停核操作可能遇到 OpenOCD 报告“Resuming after incorrect halt”并超时。参考 [Arm Cortex-M7 勘误 3092511](https://documentation-service.arm.com/static/665dff778ad83c4754308908#page=59)。调试器提示不足以定位故障原因。保留失败日志并停止后续烧录。仍在运行的同一镜像可用 `--observe-only` 重查。多相位在线采样要求头尾代次和数值关系均有效，出现持续撕裂时应单独记录，不能拼接两次读取。H743 事件最终复查使用短暂停核，块池和开发版内存用例的成功复查使用在线读取。

## 1 kHz 模拟闭环

`control_loop` 仅使用内部时钟、RAM 与两个 State 端口。`prepare.py` 复制示例并启用 SSJ1。板卡程序和归档读取器会检查两个应用的状态。下列命令只生成配置、验证镜像和预演采集。

```powershell
python tests/hardware/prepare.py f407ve control_loop
ss build target/boards/f407ve-control_loop
ss verify target/boards/f407ve-control_loop
ss cycles target/boards/f407ve-control_loop --adapter cmsis-dap
python tests/hardware/accept.py f407ve control_loop
python tests/performance/control_loop_report.py --check
```

实板采集按本页前文确认的板型、探针及执行参数进行。采集等候 1.5 秒后短暂停核，读出前 64 个任务完成记录、两个应用的故障码以及两个交替提交的控制状态，核对 Flash 后恢复运行。`--baseline` 仅适用于旧版每作业两次分派的对照，不覆盖已有记录。当前实现每作业一次分派，仅在启用 SSJ1 的测量版使用本检查。参考[测量范围和结果](../../docs/CONTROL_LOOP.md)。

对于尚未归档后续读数、同一探针上仍在执行的这一版程序，`--observe-only --progress` 将另一次读数记在 `-progress.json`。它会核对原来的烧录记录、固件和冻结的 SSJ1，不重烧，不改初次 `-cycles.json`。此操作也会短暂停核。两次读数之间只核对控制状态和累计量的变化，不增加周期样本数。

## 第六项开发镜像测试 lifecycle

[双应用工程](stand/lifecycle)只在三款已声明的 MPU 台架上运行。500 Hz，40 tick 一帧。工作应用和监督应用各占 20 tick。工作应用先验证无权停止监督应用，按周期发布序号。暂停满两帧无新消息，恢复后局部变量、已初始化数据和零初始化数据继续计数。第六帧故意在投递后执行 UDF。监督应用检查异常与清空的队列，再请求启动。第 8 帧重启和第 10 帧停止前用非消费等待确认队列可读，清理后必须返回空。第 4 代从一重新计数，仿真第 25 帧结束。实板继续运行，需两次提交一致的快照，故障记录不变，新增脉冲数必须等于新增帧数。

以 lifecycle 为例，先运行 python tests/hardware/accept.py h743zi lifecycle --seconds 2.86 查看离线计划。只有授权覆盖固件且隔离负载时才追加目标探针、型号确认和 --execute。F407、G474 额外使用 --halt-check，此操作影响采样。该工程未启用 DMA，不能验证外设停机或事务回滚。

变更后复测使用 `python tests/assurance/targets.py --build` 的独立输出目录。只有 lifecycle 支持 `--delta`，在 accept.py 的普通 lifecycle 参数后追加。脚本要求旧记录已存在且新旧 ELF 不同，拒绝覆盖已有的差异归档。计划和写前复查均取同一目录。不要用普通模式覆盖既有初测。要重放历史固件差异，需两个版本的本地 `target/bench/artifacts` 归档和完整 Git 历史。无实物归档时可离线检查公开的[差异表](../assurance/results/delta.json)，不能据此宣称重新读取了 Flash。

### F407 短显及 ADC 复查

[短显工程](../../examples/display_demo/README.md)只用于已确认的 PB10/PB11 接线。平台层沿用 I²C2 复位 HSI 配置。软件状态和外部可见字形分开评估。

[ADC 重测记录](../acceptance/validation/adc-f407.json)包括 Standard 内部 VREFINT、Protected 分步时间窗及另一个插桩镜像。`python tests/acceptance/physical.py --regression --file tests/acceptance/validation/adc-f407.json` 重新生成工程输入并核对窗口、权限、超时、样本与 512 个计费区间。芯片内部参考源不用于宣称外部模拟精度。

F4-ADC-OBS-1 仍然开放。[本轮无效读取与失败](../acceptance/validation/adc-incidents.json)与[原 D17](../acceptance/checkpoints/D17.json)均保留。尝试在线读取时再次遇到 `0x080001D1`，其中一次 23 个字有 19 个相同，固定标识与版本也异常。报告的粘滞错误码按源码只能取指定的监督者代码或带最高位的工作线程代码，不能据损坏的表头解释为一次有效故障。重复值的物理根因未确认。未重刷或复位，同一镜像三对停核采样分别推进 22、22 和 21 轮，首尾代数与提交标记一致。每次观察均自行确认加载段。

本配置建议使用 `--halt-check`，任一组不完整或含错误就整组拒收，禁止丢掉错误包再拼成成功。若要定位在线路径，固定同一 ELF、供电与调度配置，换一支探针并对比访问频率、WFI 前后及独立串口见证。停核采样无法保证未受扰动的响应时延。原始采集程序在错误附注中输出重复次数和关键标记，旧错误码与判据保持一致。

## H743 外置 NOR

[普通模板](../../examples/storage_demo/README.md)仅识别和读取。台架实验限定已核对的 LXB743ZI-P1、U6 W25Q64JV、64 MHz HSI、内部 Flash 前 128 KiB 和一次独立批准的外部空间。不要将该板的空白位置推断到另一块板上。主机可以安全重放全部原始报告，无需探针。

```powershell
python tests/host/demo_io.py
python tests/acceptance/demos_live.py --case storage_demo
python tests/acceptance/demos_live.py --case scratch
```

[六阶段记录](../acceptance/validation/nor-scratch.json)以每次实际编程和随后两个暂停快照为单位，保存工程输入、工具、制品、芯片和报告，不保存原始用户内容。`nor_fixture.py <case>` 只生成独立工程。仅在重新确认台架、供电、引脚、允许写入范围及所有前序结果后，可按本文件开头流程分别构建、核查、烧录和 `observe --halt-check`。每次动作后先确认报告提交完整，操作计数与下表相符，再做下一项。

| 工程 | 实际操作与准入条件 |
| --- | --- |
| nor_scan | 0x0B 快读。完整读取最末一扇区，其余扇区遇非 FF 即跳过。检查 2041 个扇区、实际读取 40816 字节，首次完整空白在 0x007000 |
| nor_before | 0x03 普通读两遍，核对 0x007000 至 0x007FFF 每字节 FF |
| nor_program | 再次核对整区为空、器件与保护状态，页编程一次，复核 16 字节标记和其余 FF |
| nor_readback | 更换只读镜像并复位，整区两次逐字节核对预期标记和 FF |
| nor_cleanup | 仅在完整匹配标记和其余 FF 时，执行一次 4 KiB 擦除，复核空白 |
| nor_after | 更换只读镜像并复位，两遍均为空白 |

两个有写操作的测试工程还需要为当前进程设置 `SSRTOS_NOR_SCRATCH`，格式为 `W25Q64JV@0x007000+4096:<case>:<完整小写ELF摘要>`。执行前核查探针及 `SSRTOS_BENCH_ELF`，切勿向不确定的目标复用授权。该检查保护台架流程，通用调试器无法强制此约束。异常时不得盲目重试或擦除非预期数据。程序无全片擦除和状态寄存器写入。成功动作也会消耗一次写擦寿命。每个有写操作的镜像只在启动时检查一次并尝试指定命令，没有周期性写入。复位后重新核查扇区前置状态。

首次开发中的快读测试在 16 字节后得到 `SS_BUSY`。看见 TCF 后未等待忙与 FIFO 状态完全释放。补上有界等待后，先通过 32 扇区抽样，再通过上述搜索和独立读回。见[异常记录](../acceptance/validation/nor-incidents.json)。复位保持与断电保持需分开评估。

### F407 RAM 文件系统工况

[生成说明](../../community/storage/README.md)列出本地上游输入要求。`ram_fatfs` 与 `ram_littlefs` 是 F407 无引脚、无外设、HSI、Standard 平坦地址空间的双应用测试。使用 `media_fixture.py` 复核适配器、示例、RAM 实现和库源码摘要。只有确认探针、板卡和前 128 KiB 内部 Flash 的覆盖授权且经过制品核验后才运行常规台架流程。`python tests/acceptance/demos_live.py --case media` 只重放记录。每次读取前重新挂载，写、读、满丢弃、二进制和合成故障计数均须推进。不检测 TF 卡或 SPI NOR 的持久性。

### H743 两扇区 littlefs

[实测记录](../acceptance/validation/nor-littlefs.json)对应上面的 H743、HSI、Standard 平坦映像。目标为固定的单所有者，缓存关闭。`storage_demo` 保持只读。台架镜像相互独立，普通工程不会引入写命令。上游输入与许可见[适配器说明](../../community/storage/README.md)。可在无探针环境先执行 `python tests/host/media_backends.py --littlefs <库目录>`，用真实库和 RAM 模型逐次注入错误。离线核对实板记录运行 `python tests/acceptance/board_delta.py --check --negative`。

| 顺序 | 工程 | 本次实测 |
| --- | --- | --- |
| 1 | nor_map | 单线 03h 全读前八个扇区两遍，返回两次空白位图 0xF0。只公布空白位，不保存已有内容 |
| 2 | nor_create | 授权区为 [0x6000,0x8000)。两次确认完整空白后格式化，两个已空扇区无需物理擦除。应用经 `ss_service_storage_littlefs` 写入并重新挂载，读回 8 字节。13 个 16 字节编程命令逐个比对地址、数据和回读 |
| 3 | nor_mount | 重刷只读镜像，复位并从实际 NOR 挂载，独立读出 `/SS000000.BIN`，核对所有 8192 字节，零写零擦 |
| 4 | nor_clear | 两遍逐字节比对本次文件系统布局和未用空白字节。只在完全匹配时各擦除 1 次，再核对空白 |
| 5 | nor_empty | 更换只读镜像并复位，独立读回全部空白 |

板上镜像均用 `tests/hardware/nor_fixture.py <工程名>` 生成。创建和挂载另传 `--littlefs <库目录>`，脚本校验固定源文件及许可证字节。构建后用 `ss verify` 核对，检查相同探针、板号、EF4017、SFDP、保护状态和实际扇区授权，前一步成功才可进入下一步。确认本次镜像后，只有写和清理两个操作要求单独的 `SSRTOS_NOR_SCRATCH`，形式为 `W25Q64JV@0x006000+8192:<工程名>:<完整小写ELF摘要>`。严禁将该区域视为其他板子的可用区。写入中断或数据不符时停止并保持现场。

[写入表](stand/nor/lfs_plan.h)由 littlefs v2.11.2 在主机 RAM 上按相同配置生成，O0 与 Os 结果相同。主机测试重跑整个格式化、创建、读回和卸载，任一地址、内容或顺序不符即拒绝。测试只覆盖固定的两块介质、单个小文件和 MCU 复位。没有检验断电原子性、磨损均衡、满卷恢复、长时间运行或 Protected 存储隔离。板上文件系统没有用作日志后台。
