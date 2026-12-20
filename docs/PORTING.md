# 移植契约

1. 更换 PCB 时确认封装、时钟、引脚、引脚冲突、外部设备和测试负载。
2. 同系列 MCU 核对内存、IRQ、勘误和外设实例，不能只替换名称。
3. 新系列按 IP 类型实现 PLATFORM，再接通现有 ARCH。
4. 新架构实现中断入口、初始现场、上下文保存、异常返回和特权机制，独立验证。

|操作|输入与结果|约束|验证|
|---|---|---|---|
|构造上下文|入口、对齐栈、退出陷阱到初始 SP|仅启动或安全重启时，检查边界|寄存器回读、栈哨兵|
|切换|旧 SP 和异常返回状态到新 SP|不可阻塞，最低优先级，保存所有非易失寄存器|抢占、嵌套及 FPU 压力|
|临界区|保存和恢复中断屏蔽值|支持嵌套，不能恢复到错误级别|并发唤醒|
|计时|单调经过量及下一绝对事件|最大间隔小于半周期，不能丢失溢出|回绕、超时、预算|
|保护|应用分区和权限到寄存器|特权态配置，切换前同步，非法配置拒绝|未授权读写及执行|
|故障|异常号、现场及状态到记录|不可信栈需先验界，不能安全恢复时扩大隔离|故障注入|

平台限制必须由构建器拒绝或在开发证据中显式列出。不提供默认成功的替代驱动。

## 移植向导

```powershell
ss port new D:\Work\control_board --mcu STM32F407VGT6 --level pcb
ss port inspect D:\Work\control_board
ss port generate D:\Work\control_board
ss port check D:\Work\control_board --svd D:\DevicePack\chip.svd
ss port test D:\Work\control_board
ss port report D:\Work\control_board
```

选择 pcb、part、family 或 arch。new 要求空目录，使用无外部引脚的参考配置。未知芯片只能生成带零容量的移植草案，check 和 build 都拒绝。inspect 展示当前芯片、驱动子集、复用候选和检查缺口。generate 在 .ss/port 下生成 required.rs 接口契约、inspection.json 与 checklist.md。模板只有 trait 声明，不能作为已实现的驱动链接到固件。

SVD 可选。读取本地 UTF-8 的设备名称、外设基地址和中断清单，比较配置中已选实例与 IRQ。当前不展开派生寄存器、别名或数组，也不会由 SVD 推断 PCB 连线。含外部定义的文件拒绝。check 仅证明静态约束通过。test 在支持的模拟芯片上启动普通项目，利用本地 GDB 观察首次分派、至少一个应用入口和之后三个 SysTick。它不证明所有线程健康，也不证明外设或实时时序。report 分开显示真实构建与模拟构建的证据可用性。

## IOC 导入

```powershell
ss import-ioc tests/host/fixtures/reference.ioc --json
ss import-ioc tests/host/fixtures/reference.ioc D:\Work\control_board
ss import-ioc tests/host/fixtures/reference.ioc D:\Work\control_board --apply
```

输入为 UTF-8 CubeMX 属性表。无歧义时识别 CPN、UserName、封装。型号范围无法唯一确定时需提供 --mcu。测试资料是自行构造的用例，不代表实际板卡。工具列出引脚、外设、复用、时钟意图、DMA、IRQ、冲突、未识别字段和建议的 hardware.toml。按 [CubeMX 用户手册 UM1718 的时基章节](https://www.st.com/resource/en/user_manual/dm00104712-stm32cubemx-for-stm32-configuration-and-initialization-c-code-generation-stmicroelectronics.pdf#page=123) 检查 HAL 与系统时基的占用。属性格式另参考[公开 F407 工程的 IOC](https://github.com/prtzl/stm32/blob/master/STM32-project-template.ioc)。

* 默认预览。--out 写入一个全新的 TOML 文件。--apply 替换工程的引脚和设备表，保留同型号工程板名及内存限额，先校验并备份。
* 默认 init = 0。--enable USART2,GPIOD 只将列出的设备标为由 SSRTOS 初始化。未启用时 DMA 请求只记入 external 的注解。启用时再检查固定映射。时钟保持受支持的复位配置，不直接套用 PLL 分频。
* 本版不运行 CubeMX、HAL 源或任意初始化脚本。引入自行审阅的厂商初始化代码时，必须先划分所有权。内核独占异常向量、SysTick、SVC 与 PendSV。同一硬件不得在两个初始化流程中重复启用。已识别 IRQ 编号只代表配置分配，实际 ISR 覆盖见驱动说明。

## STM32F103C8T6 · LQFP48

[ST 数据手册 DS5319](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf) 和 [ST CMSIS 设备定义](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xb.h) 对应中容量 Cortex-M3。配置限定 Flash 64 KiB、SRAM 20 KiB、复位 HSI 8 MHz、43 个外部向量槽、软浮点 ABI。C 使用 -mcpu=cortex-m3 -mfloat-abi=soft，Rust 使用 thumbv7m-none-eabi。此型号缺少 MPU，拒绝开启 MPU 和 Protected。

```powershell
ss port new D:\Work\m3_control --mcu STM32F103C8T6 --level family
ss build examples/f103
ss port test examples/f103
ss test tests/simulation/f103
ss build tests/hardware/f103
ss flash tests/hardware/f103
```

F103 的 SPI1、I²C、双串口和 ADC1 见 [F103 外设表及测试边界](F103.md)。

默认 examples/f103 不更改引脚。最后一条仅预演。台架工程使用 PA2/PA3 上的 USART2 和内部 TIM2。可选 TIM2_CH1 为 PA0。GPIO 使用默认复用和 CRL/CRH，保留调试、时钟及 BOOT1，PC13 使用前应核对数据手册对输出驱动和负载的限制。串口按 16 倍采样，校验分频器与不超过 2% 的理论分频误差，实际链路另计 HSI 误差。TIM2 采用 1 µs 时间基和 1 到 65535 µs 周期。Flash 接口只允许对齐读取。

[QEMU 的 STM32 机型](https://www.qemu.org/docs/master/system/arm/stm32.html) 中 netduino2 使用 F205。选用它覆盖 M3 CPU、Thumb 指令、异常和定时器，链接范围保留目标 F103 的 64/20 KiB 限制。本机 QEMU 10.0.2 的 stm32vldiscovery 模型只有 8 KiB SRAM，放不下以 20 KiB 顶部作为初始 MSP 的原始布局。不能通过此次运行认定 F103 时钟、引脚、总线、DMA 或实时时间已验证。

## STM32G474RET6 与 STM32G474RCT6 · LQFP64

[ST 数据手册 DS12288](https://www.st.com/resource/en/datasheet/stm32g474re.pdf) 和 [G474 CMSIS 定义](https://github.com/STMicroelectronics/cmsis-device-g4/blob/master/Include/stm32g474xx.h) 对应 Cortex-M4F，102 个外部向量槽，HSI16，RE 和 RC 的 Flash 上限分别为 512 和 256 KiB。三板隔离台架只使用前 128 KiB。RAM 只分配 SRAM1 和 SRAM2 的连续 96 KiB。另有 32 KiB CCM 及别名，当前链接脚本不分配，未把别名重复计入空闲容量。复用 F407 的 ARMv7E-M 异常、浮点现场、权限和静态分区机制。支持 Standard 和 [Protected 开发构建](PROTECTED.md)。QEMU 使用 F405 作为 M4F 代理，无法运行 G474 特有外设。

* examples/g474 无活动引脚，tests/simulation/g474 使用 256 轮抢占及通知检查。tests/hardware/g474 配置 PA0 模拟输入、PA2/PA3 串口、无引脚的 TIM1 和内部 FDCAN 回环。需要明确核对供电、参考电压、PA0 电压和串口连接。
* USART2 采用新式 ISR、RDR、TDR，DMA1 通道 1 对应 DMAMUX1 通道 0，使用 [ST 定义的请求号 27](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Inc/stm32g4xx_hal_dma.h)。传输源为内核中最多 64 字节的专用 SRAM 缓冲区，IRQ 11。此组合不支持 Tickless。
* TIM1 为 1 µs 基准，周期范围 1 到 65535 µs。显式分配 PA8 复用 6 才开放 CH1 与主输出使能。未接管死区、互补输出和制动信号。ADC1 使用 PA0/PA1 通道 1/2，同步 HCLK/2，先稳定内部稳压器再校准和使能。依据 [ST ADC LL 时序常量](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Inc/stm32g4xx_ll_adc.h) 留出延迟，等待有次数上限。实际采样时间、源阻抗和误差需上板测量。
* FDCAN1 采用 PCLK1 及时钟默认分频，固定消息 RAM 布局参考 [ST G4 FDCAN 驱动定义](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Src/stm32g4xx_hal_fdcan.c)。内部回环配置不占引脚。外部模式需要 PA11/PA12、独立收发器和匹配的网络时序。未验证 HSI 作为实车或工业总线时钟的适用性。
* tests/host/fixtures/g474.ioc 演示从外部 CAN 及 PWM 配置导入，默认全部停用。运行 python tests/host/platforms.py 仅对临时工程应用配置并编译，不连接硬件。

## STM32H743ZIT6 · LQFP144

使用 [ST 数据手册 DS12110 §3.3.2](https://www.st.com/resource/en/datasheet/stm32h743zi.pdf#page=26) 中 H743 的容量与 [H743 CMSIS 定义](https://github.com/STMicroelectronics/cmsis-device-h7/blob/master/Include/stm32h743xx.h)。不能将同一数据手册中 H742 的 SRAM 规格套用到 H743。冷复位 HSI64，参考配置不改 SYSCLK 和 APB 分频。编译目标为 Cortex-M7、fpv5-d16、硬浮点、150 个外部向量槽，向量表按 1024 字节对齐。支持 Standard 和 [Protected 开发构建](PROTECTED.md)。参考配置不依赖外部晶振。

|内存|基址|容量|用途|
|---|---|---:|---|
|ITCM|0x00000000|64 KiB|记录指令 TCM 边界，当前不放置代码|
|DTCM|0x20000000|128 KiB|可选主 RAM，仅用于无串口 DMA 的配置|
|AXI SRAM|0x24000000|512 KiB|默认主 RAM，内核、线程、应用分区和 DMA 暂存区|
|SRAM1|0x30000000|128 KiB|D2，可达性模型|
|SRAM2|0x30020000|128 KiB|D2，可达性模型|
|SRAM3|0x30040000|32 KiB|D2，可达性模型|
|SRAM4|0x38000000|64 KiB|D3，可达性模型|
|Backup SRAM|0x38800000|4 KiB|保留，不用于 DMA|

在 hardware.toml 顶级设置 ram_bank 为 "Main" 或 "DTCM"。选 DTCM 时同时把 ram_bytes 限制在 131072 以内。默认不把其它内存域、别名和板外存储器计入主 RAM。ss port inspect 和两个图形宿主提供可达性表。按照 [ST 关于不同 DMA 控制器及数据缓存的说明](https://community.st.com/t5/stm32-mcus/dma-is-not-working-on-stm32h7-devices/ta-p/49498) 处理 DMA1/2、BDMA、MDMA。可达性表只描述芯片总线和 SDK 保留限制，已接入实际事务的是 DMA1 Stream0 的 USART2_TX，使用 [DMAMUX 请求号 44](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Inc/stm32h7xx_hal_dma.h)。其余控制器未接入传输。

### 缓存与地址一致性

icache 和 dcache 分别控制一级指令和数据缓存，缺省为 false。examples/h743 显式启用两者。最低前提为冷启动、无其它启动代码留下的脏缓存。初始化检测缓存组数、四路结构及 32 字节缓存行。依据 [PM0253 表 17](https://www.st.com/resource/en/programming_manual/pm0253-stm32f7-series-and-stm32h7-series-cortexm7-processor-programming-manual-stmicroelectronics.pdf#page=35) 匹配默认区和 MPU 区属性，代码为 WT，SRAM 为 WBWA。应用数据和栈保护区仍设为禁止执行。

DMA 事务的有效负载长度和缓存维护覆盖范围分开计算。单独保留对齐的 64 字节暂存区。发送前整行写回至一致点，屏障后才能交给 DMA。接收维护原语在移交前执行整行写回并失效，确认硬件停机后再次失效。该接收原语已做模型测试，当前 UART RX 使用轮询。不能对任意未对齐的用户地址直接取整并失效，否则会影响其它对象。参考 [AN4839](https://www.st.com/resource/en/application_note/an4839-level-1-cache-on-stm32f7-series-and-stm32h7-series-stmicroelectronics.pdf) 和 [Arm Cortex-M7 缓存接口](https://arm-software.github.io/CMSIS_6/main/Core/group__Dcache__functions__m7.html)。实际缓存一致性仍待使用逻辑分析仪和循环校验数据验证。

### 外设与仿真

tests/hardware/h743 使用串口 DMA、TIM1 计数及 FDCAN1 内部回环。FDCAN 使用 H7 的可编程消息 RAM 布局。FDCAN1 和 SDMMC1 共用 PLL1Q，HSI64 经 M=10、N=50、Q=10 得到 32 MHz。若存在其它 PLL 所有者或频率不符，拒绝初始化。SDMMC1 默认禁用，候选为 PC8、PC12、PD2，单线 200 kHz。识别模式仅接受 0、8、13、41、55 号识别或状态命令。启用[分步扇区读取](SD_READ.md)后改为独占只读，禁止应用直接提交卡命令。供电、外部上拉、卡检测和时钟稳定条件应先行确认。时钟选择见 [ST RCC LL 定义](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Inc/stm32h7xx_ll_rcc.h)，卡接口见 [ST SDMMC LL 定义](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Inc/stm32h7xx_ll_sdmmc.h)。

[QEMU MPS2-AN500](https://www.qemu.org/docs/master/system/arm/mps2.html) 是独立的 Cortex-M7 代理平台。测试镜像代码和 RAM 分别位于 0x00000000 和 0x20000000，测试构建依据这一映射重算分区、栈和证明输入。独立检查器从命令行选择的构建类别重新推导地址，核对镜像中的仿真标识和 HEX 入口。M7 仿真不开缓存，不模拟 STM32 的 RCC、DMA 或内存时序。硬件入口只接受目标构建类别。

### H743 外接 SDRAM 试算

在硬件页添加试算，或把 [测试输入](../tests/host/fixtures/sdram.toml) 中的 `[sdram]` 表加入 H743 工程的 hardware.toml。测试值只用于演示，实际参数须来自所选 SDR SDRAM 及其温度等级、板级时钟范围和布线。保存前 CLI 和两个编辑器共用 SS210 检查。可按下列顺序复核。

```powershell
ss validate . --json
ss port inspect . --json
ss port generate .
Get-Content .ss/port/sdram.json
```

试算针对默认映射、单颗器件、单个 Bank、64 MHz FMC 输入、分频 2 或 3。第 1 和第 2 个 Bank 的控制器地址分别为 0xC0000000 和 0xD0000000。rows 和 columns 分别是行、列地址位数，width 是数据位宽。容量以字节表示，计算式为 `2^(rows + columns) × internal_banks × width / 8`。计算结果不代表封装已引出足够引脚。控制器地址和共享字段见 [ST RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和 [ST FMC 配置代码](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Src/stm32h7xx_ll_fmc.c)。

- max_clock_hz 要满足所选 CAS 与器件速度等级。选取标称频率仅适用于试算，评审时还须覆盖时钟公差。
- startup_us 为启用时钟后等待时间，tmrd_clocks 为装载模式寄存器后的周期数。其余最短时间用 ns，换算为 SDCLK 时向上取整。cycles 按 tMRD、tXSR、tRAS、tRC、tWR、tRP、tRCD 排列。tRC 覆盖 tRFC 和 tRAS 与 tRP 之和。tWR 还受 [FMC_SDTR 约束](https://community.st.com/ysqtg83639/attachments/ysqtg83639/stm32-mcu-products-forum/58237/1/RM0433.pdf#page=863)。
- refresh_window_us 和 refresh_cycles 应取自温度范围内最严格的刷新窗口及其刷新次数。使用完整分式向下取整每次刷新间隔，再扣除 20 周期。检查 [FMC_SDRTR 计数下限与冲突值](https://community.st.com/ysqtg83639/attachments/ysqtg83639/stm32-mcu-products-forum/58237/1/RM0433.pdf#page=866)。样例 64 ms、4096 次、32 MHz 对应 COUNT=480。减半窗口得到 230。
- sdcr_mask_value 和 sdtr_mask_value 每项为掩码和写入值，两项依次对应 Bank 1、2。Bank 2 仍使用 Bank 1 的公共位。sdrtr_count 为未移位计数。命令按时钟启用、上电等待、全部预充电、连续 8 次自动刷新、装载模式寄存器、设置刷新计数的顺序执行。模式为顺序访问、突发长度 1、单次写。一个步骤失败立即终止。

[无堆初始化顺序与控制器接口](../platform/stm32/src/sdram.rs) 可供编写板级适配器时使用。适配器需要实现供电和复位前提、FMC 时钟和引脚、寄存器掩码、带超时的命令完成判断及可靠延时等。完成控制器初始化后还要验证地址线、数据线、刷新保持、高温、缓存属性、DMA 并发和系统复位。SDK 默认不调用板外初始化，不猜测封装布线，不创建 MPU 授权，不分配链接空间。工具输出始终列出 linked_bytes 为 0。试算仅支持一个器件，不能叠加两份独立试算配置双 Bank。

## ESP32-C3 实验裸机

```powershell
. .\scripts\env.ps1
.\scripts\setup-esp.ps1 -Packages esptool,qemu-riscv32,riscv32-esp-elf
rustup target add riscv32imc-unknown-none-elf
ss doctor
ss build examples/esp32c3
ss verify examples/esp32c3
ss test examples/esp32c3
ss verify examples/esp32c3 --simulation
python tests/host/esp.py
```

Windows x64 默认使用 D:\Tools\Environment\Espressif。设置 SS_TOOLS 可替换父目录，SS_ESP_TOOLS 可指定运行时工具子目录。脚本使用 CPython 3.14 以及独立 venv，按 [IDF 工具清单](https://github.com/espressif/esp-idf/blob/v5.5.2/tools/tools.json) 固定交叉 GCC 和 Espressif QEMU，下载项带 SHA-256。esptool 5.1.0 仅用于版本查询和离线 elf2image。生成镜像和测试都不打开设备。其他主机需自行提供同版本工具，可指定 SS_ESPTOOL、SS_ESP_RISCV_GCC 与 SS_ESP_QEMU_C3。仿真要求 QEMU 含 esp32c3 机型。

- 使用同一个 Rust CoreState 和 RV32 整数异常入口。单核、可信 M 模式、不需要原子读改写扩展。硬件配置的 40 MHz 表示参考晶振，CPU 实际频率、Flash 芯片及启动状态尚待确认。静态线程支持睡眠、抢占、退出、时间片、应用内通知、固定预算和时间窗。端口连接、服务、扩展库、引脚驱动、PMP、动态配置和 Protected 未开放。
- 入口 0x40380000，IRAM 前 128 KiB 存放指令，对应数据别名 0x3fc80000 至 0x3fc9ffff。DRAM 从 0x3fca0000 起使用 128 KiB，顶部保留 16 KiB 异常栈。保持两个物理区无重叠。参考 [C3 技术手册](https://documentation.espressif.com/esp32-c3_technical_reference_manual_en.pdf#page=94) 和 [寄存器定义](https://github.com/espressif/esp-idf/tree/v5.5.2/components/soc/esp32c3/register/soc)。
- 通过 TIMG0 T0 以 40 分频计时，使用中断矩阵第 32 个源（从 0 编号）和 CPU 中断 1。异常过程中屏蔽嵌套。按 [QEMU C3 模型](https://github.com/espressif/qemu/blob/esp-develop-9.2.2-20250817/hw/riscv/esp32c3.c) 测试。等待通知时，低优先级线程在连续 440 万条循环指令内无系统调用，时钟仍须使高优先级线程恢复。系统调用临近返回时也检查已锁存的闹钟，防止屏蔽中断期间的事件在模拟器中滞留。长关中断区可能合并闹钟，不能从此测试得出最坏时延。
- 校验器逐项解码 32 个入口跳转、ELF 程序头、线程表和稀疏 HEX。HEX 为 RAM 装载地址。BIN 为 [Espressif ROM 格式](https://docs.espressif.com/projects/esptool/en/latest/esp32c3/advanced-topics/firmware-image-format.html)，含两段、校验字节、摘要。两个段的内容必须逐字节等于 ELF。报告分别计算 ROM 文件、IRAM 和 DRAM。摘要只检测一致性。
- 仿真先直接加载 ELF，再经芯片模型的 ROM 从临时 2 MiB Flash 模型加载 BIN。测试程序需在 SS_SIMULATION 条件下调用 ss_arch_simulation_end。两份 UART0 输出分别存入 .ss/simulation/qemu-ram.log 和 qemu-rom.log。普通构建不会通过 UART 写诊断，未接管无线、看门狗、eFuse 或板级电源。测试结束后终止本工具启动的仿真子进程。固件文件不能直接作为通用量产镜像。实板烧录、监控和调试命令拒绝实验机型。

## ESP32-S3 实验裸机

```powershell
. .\scripts\env.ps1
.\scripts\setup-esp.ps1
ss doctor
ss build examples/esp32s3
ss verify examples/esp32s3
ss test examples/esp32s3
ss verify examples/esp32s3 --simulation
ss port new D:\Work\s3_demo --mcu ESP32S3 --level arch
ss port test D:\Work\s3_demo
```

使用 [esp-rs Rust 1.100.0.0](https://github.com/esp-rs/rust-build/releases/tag/v1.100.0.0) 的 Xtensa 编译器及随附源码直接构建 core 和 compiler_builtins。工具包位于独立 Espressif 子目录，避免替换桌面与 ARM 使用的 Rust。Windows 脚本不需要通过 MSVC 编译主机构建脚本。CLI 可读取 SS_ESP_RUSTC、SS_ESP_SYSROOT、SS_ESP_XTENSA_GCC、SS_ESP_XTENSA_OBJCOPY 和 SS_ESP_QEMU_S3。toolchain.json 记录版本和两个目标库的 SHA-256。

系统调用采用窗口 ABI，适配器先建立栈帧，再使用 a7 表示操作，a2 至 a4 表示参数，通过 a2 返回结果。使用专有扩展的应用不在本配置范围内。运行前检查 RAM、时钟和启动路径，参见 [多核说明](MULTICORE.md) 及 [S3 系统寄存器](https://documentation.espressif.com/esp32-s3_technical_reference_manual_en.pdf#page=828)。仅提供 RAM 装载镜像，参考 2 MiB Flash 不表明目标板实际容量。物理烧录入口禁用。建议在包含空格的测试目录先运行 `python tests/host/esp.py`，它还覆盖 C3，需要两个目标的工具。

## Armv6-M 的 CPU 参考目标

`QEMU_NRF51` 采用 [QEMU 10.0.2 的 nRF51 模型](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/nrf51_soc.c)，使用 16 MHz、零地址的 256 KiB 代码区、0x20000000 起始的 16 KiB RAM 和 32 路外部中断槽。`ARM_M0PLUS_REF` 复用该内存图，用 Cortex-M0+ 编译器选项，在 [microbit](https://www.qemu.org/docs/master/system/arm/nrf.html) 的 Cortex-M0 模型做指令集代理测试。两者均无引脚和设备映射，禁止通过这两个参考配置启动实板烧录或调试。转到具体芯片时需完成真实时钟、引脚、向量表和板级驱动适配。

[启动和异常入口](../arch/arm/entry_v6m.S) 不重定位向量表，预留未实现的系统异常。线程使用 PSP，异常使用独立 MSP。进入 PendSV 后先检查栈范围与哨兵，保存 R4 到 R7，再用这四个低寄存器中转 R8 到 R11，最后保存 EXC_RETURN。恢复顺序相反。异常入口只使用 PRIMASK，不依赖 BASEPRI 或浮点。HardFault 使系统停机，不能在这些配置下承诺应用级硬件隔离与恢复。

[公共调用入口](../arch/arm/syscalls.S) 在 Thumb-1 上借用 R0 装载调用号并移入 R12，临时成对保存和还原 R0、R1。SVC 触发前 SP 已还原，调用参数仍为 R0 至 R3。若被抢占，额外 8 字节临时栈也要计入线程栈深。调用入口为 12 字节，Thumb-2 仍为 8 字节。独立复核器按目标检查指令、返回方式、保留向量和线程退出地址。

```powershell
rustup target add thumbv6m-none-eabi
ss new counter m0
ss test counter
ss verify counter --simulation
ss new bridge m0plus
ss test bridge
python tests/host/thumb.py
python tests/host/target_timing.py
```

C 示例只有低优先级线程写入活动计数，使用原子加载和存储，未要求 Armv6-M 提供原子读改写指令。Rust 示例通过事件与有界队列交换序号。对于依赖原子 CAS、复杂同步或特定设备的扩展，需单独评估目标支持。

## Cortex-M 参考目标

`ss catalog` 的 `cpu_reference` 标记只提供指令集、异常和定时器的实验环境。它们没有板级引脚、烧录计划或硬件计时结论。CPU 列是编译选项，执行列给出 QEMU 实际使用的内核。

| 配置 | 编译 CPU | 执行 | 代码起点 / KiB | 数据起点 / KiB | 外部 IRQ |
| --- | --- | --- | --- | --- | --- |
| QEMU_NRF51 | M0 | microbit M0 | 0 / 256 | 0x20000000 / 16 | 32 |
| ARM_M0PLUS_REF、ARM_M1_REF | M0+、M1 | microbit M0 代理 | 0 / 256 | 0x20000000 / 16 | 32 |
| QEMU_AN505 | M33 | mps2-an505 M33 | 0x10000000 / 512 | 0x30000000 / 32 | 124 |
| ARM_M23_REF、ARM_M35P_REF | M23、M35P | mps2-an505 M33 代理 | 0x10000000 / 512 | 0x30000000 / 32 | 124 |
| QEMU_AN547 | M55 | mps3-an547 M55 | 0 / 512 | 0x20000000 / 512 | 128 |
| ARM_M52_REF、ARM_M85_REF | M52、M85 | mps3-an547 M55 代理 | 0 / 512 | 0x20000000 / 512 | 128 |

范围和中断数按 QEMU 10.0.2 的 [nRF51](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/nrf51_soc.c)、[MPS 模型](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/mps2-tz.c#L1215-L1348)与 [SSE](https://github.com/qemu/qemu/blob/v10.0.2/hw/arm/armsse.c#L927-L955) 选择，代码容量沿用工具中的 flash_bytes 名称，包括使用 TCM 的模型。代理仅覆盖公共指令与在该模型上实际走过的异常路径，不能说明目标芯片存在相同的扩展、外设、存储或时序。计时示例按配置标称频率调整假设，未校准虚拟机的墙钟。

Armv8-M 以安全状态单域启动，使用独立主栈和线程栈下限。在调度时写入并回读所选线程的 PSPLIM。M23 使用基线指令集，不启用浮点。主线使用单精度标量浮点和独立的 SecureFault 入口，向量位置参考 [CMSIS 启动模板](https://github.com/ARM-software/CMSIS_6/blob/main/CMSIS/Core/Template/Device_M/Source/startup_Device.c)。M52、M55、M85 的 C 编译禁用 MVE，Rust 使用兼容的标量目标。尚未支持 MVE 上下文、TrustZone 跨域切换及这些参考配置的 MPU 隔离。

```powershell
rustup target add thumbv6m-none-eabi thumbv8m.base-none-eabi thumbv8m.main-none-eabihf
ss new dual m33
ss test dual
ss verify dual --simulation
ss port new timers --mcu QEMU_AN547 --level arch
ss test timers
python tests/host/cortex_models.py
python tests/host/target_timing.py QEMU_AN505 QEMU_AN547 ARM_M23_REF
```

[上下文测试](../tests/host/cortex_models.py)对每个配置构建普通和仿真固件，在实际模型上执行 256 轮。每次生成的仿真映像还要经过三次属性不一致的拒绝测试。[周期任务测试](../tests/host/target_timing.py)会校验两条时限的条件证明，运行 16 帧，独立复核两个映像。测试均不接触实板。
