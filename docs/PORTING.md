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

默认 examples/f103 不更改引脚。最后一条仅预演。台架工程使用 PA2/PA3 上的 USART2 和内部 TIM2。可选 TIM2_CH1 为 PA0。GPIO 使用默认复用和 CRL/CRH，保留调试、时钟及 BOOT1，PC13 使用前应核对数据手册对输出驱动和负载的限制。串口按 16 倍采样，校验分频器与不超过 2% 的理论分频误差，实际链路另计 HSI 误差。TIM2 采用 1 µs 时间基和 1 到 65535 µs 周期。Flash 接口只允许对齐读取。

[QEMU 的 STM32 机型](https://www.qemu.org/docs/master/system/arm/stm32.html) 中 netduino2 使用 F205。选用它覆盖 M3 CPU、Thumb 指令、异常和定时器，链接范围保留目标 F103 的 64/20 KiB 限制。本机 QEMU 10.0.2 的 stm32vldiscovery 模型只有 8 KiB SRAM，放不下以 20 KiB 顶部作为初始 MSP 的原始布局。不能通过此次运行认定 F103 时钟、引脚、总线、DMA 或实时时间已验证。
