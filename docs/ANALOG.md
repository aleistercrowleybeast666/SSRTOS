# 用内部参考通道检查 ADC

用一块板就能检查驱动初始化、通道授权、转换、应用取回数据和采样计时。三个型号共用 [Reference_Run](../tests/hardware/stand/adc.c)。程序不分配 GPIO，不启用 PWM，也不需要外接电压。目标是核实 12 位原始码的读取流程。没有输入标准源、VDDA 实测值、逐片校准数据和温度记录时，不根据原始码估算电压或精度。

|台架|实例及通道|计数器|硬件资料|
|---|---|---|---|
|F407VE|ADC1 IN17，TSVREFE|TIM2|[F407 设备定义](https://github.com/STMicroelectronics/cmsis-device-f4/blob/master/Include/stm32f407xx.h) · [F4 ADC LL](https://github.com/STMicroelectronics/stm32f4xx-hal-driver/blob/master/Inc/stm32f4xx_ll_adc.h)|
|G474RC|ADC1 IN18，VREFEN|TIM1|[G474 设备定义](https://github.com/STMicroelectronics/cmsis-device-g4/blob/master/Include/stm32g474xx.h) · [G4 ADC LL](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Inc/stm32g4xx_ll_adc.h)|
|H743ZI|ADC3 IN19，VREFEN|TIM1|[H743 设备定义](https://github.com/STMicroelectronics/cmsis-device-h7/blob/master/Include/stm32h743xx.h) · [H7 ADC LL](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Inc/stm32h7xx_ll_adc.h)|

F103C8 使用独立的[低资源示例](../examples/f103_adc/README.md)，同样支持 ADC1 通道 17。F103 只做模型与构建检查，未纳入上述三板测量。

## 最小授权

例如 H743ZI，先在 `hardware.toml` 中声明内部通道。`irq` 是设备映射的一部分。此例轮询转换结束，不打开 ADC 中断。Studio 的外设页支持勾选 `VREFINT`。

```toml
[[devices]]
name = "ADC3"
irq = 127
settings = {init=1, vrefint=1}
```

在 `system.toml` 的所属 `[[apps]]` 下填写。使用示例计时代码时还需授权对应定时器的读操作。

```toml
permissions = [{device="ADC3", rights=["read"], first=19, last=19}]
```

应用使用 `ss_driver_adc_read(SS_DEVICE_ADC3, 19, &sample)` 或 Rust 设备句柄的 `adc(19)`。检查返回值后再使用结果。F407 与 G474 上若同时使用外部模拟输入，应另列引脚映射和对应通道的授权。验证器会逐个检查闭区间中每个通道。未启用的实例、未分配的通道、跨过空洞或加入写权限会被拒绝。这个单次读取示例在 H743 上使用 ADC3 内部参考。更多实例、片内温度和 VBAT 见[常规序列](STM32_ADC.md)。

驱动在复位 HSI 频率下使用长采样时间。F407 检查 STRT、EOC 与 OVR。G474、H743 使用稳压器启动等待、单端校准及就绪检查。H743 还按芯片版本决定 BOOST 设置，见 [ST H7 校准和时钟处理](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Src/stm32h7xx_hal_adc.c#L3707-L3736)。布局和配置复核不能证明模拟外设可用。

## 同步与分步采样

Standard 默认保留同步读取。一次 SVC 最多轮询 EOC 2048 次，须将整个临界区计入响应时间分析。配置 `settings = { init=1, vrefint=1, stepped=1 }` 可切换到分步读取。Protected 对已启用的 ADC 自动选用分步读取，拒绝 `stepped=0`。分步读取要求周期 tick 和设备授权检查。两种模式使用同一个 C / Rust 接口，只有成功才更新样本。

1. 第一次调用提交一次转换，返回 `SS_WOULD_BLOCK`。同一线程用相同的设备和通道重试，每次重新检查授权和当前线程栈上的输出地址。每次只取一次硬件状态，未完成时返回 `SS_WOULD_BLOCK`。应用应及时重试，可以在两次调用之间处理其他工作。
2. 收到 `SS_OK` 后才使用 12 位样本。硬件报告溢出时返回 `SS_OVERFLOW`。另一个线程或不同通道不能接收在途结果，返回 `SS_BUSY`。越权通道始终返回 `SS_DENIED`。
3. 超时为 `ceil(tick_hz / 1000) + 1` 个 tick，500 Hz 时为 2 tick。每个配置线程有独立的超时回执，须用原通道取走 `SS_TIMEOUT` 后才能切换通道。线程退出、应用停止或重启会清理对应请求和回执。
4. 超时或撤销后，控制器保留在丢弃状态。下一个获准请求先检查旧转换，未完成时返回 `SS_BUSY`，已完成时先丢弃旧值，再开启新的转换。若硬件永久无法完成，需要平台维护或复位。此规则仅用于无 DMA、无中断、无外部触发、无应用内存目标的单次输入。不能用来授权回收 DMA 内存。

[主机状态机](../driver/src/adc.rs)、[STM32 寄存器处理](../platform/stm32/src/adc.rs)和[ARM 入口](../arch/arm/driver/adc.rs)分别处理线程归属、控制器状态与用户地址。另见[驱动临界区审查](DRIVER_TIMING.md)。

## Protected 内部采样台架

运行 `python tests/host/adc_window.py --matrix` 会在临时目录构建三种双应用镜像和一个 F103 Standard 分步镜像，检查编译参数，并用合成数据检查报告拒绝逻辑。设备复核脚本不会自动连接硬件。

[台架工程](../tests/hardware/stand/adc_window)使用 500 Hz tick，40 tick 一帧，两个应用各占 20 tick。worker 每帧验证一个内部参考值，故意放弃下一次转换，在下一帧验证超时及新样本。同时使能纯内部定时器比较，检查前帧比较和溢出标志、停机后计数和重新配置。supervisor 验证六字队列、任务进度和没有授权时的拒绝。采集至少等到两帧完成。两组一致的 SWD 快照应有递增帧号，超时和计时器检查次数均为已完成帧数减一。完整验收条件见[解码器](../tests/hardware/adc_window.py)。900..3200 是原始码的筛选区间，不能推导电源精度或外部通道校准结论。

## 复现

```powershell
python tests/host/adc.py --matrix
python tests/hardware/prepare.py h743zi adc
ss build target/boards/h743zi-adc
ss verify target/boards/h743zi-adc
```

第一条命令在隔离目录检查三套配置、构建和镜像，使用合成数据测试采样解码器。每次运行都不连接硬件。后面三条命令生成可单独复核的目标工程。F407VE 或 G474RC 时相应换成 `f407ve` 或 `g474rc`。代理仿真器没有覆盖这三个目标的实际参考源。

实机步骤和探针选择见[台架说明](../tests/hardware/README.md)。先确认映像及目标，再烧录、采集并归档。固件先尝试未授权的相邻通道，要求返回 `SS_DENIED` 并保留原输出值。随后丢弃启用后的第一个合法样本。每轮连续取 32 个样本，以名义 1 MHz 的定时器读数计时，再睡眠 20 tick。计时包含两次读计数器之间的调用与打断，不能单独推断 ADC 的转换延迟。计数器每 60000 次计数回绕，固件另用 SysTick 拒绝跨越 60 tick 的批次。

报告头、提交序号和尾部代次必须匹配。非停核采集在两个时间段各要求至少两次完整读取。保留各段最后一批的 32 个原始码、最小值、最大值、均值、轮数及实测计数差。900..3200 是台架排除悬空、全零和饱和等明显异常的宽阈值。通过它不能确认引脚接线、外部信号或测量精度。

## 片内参考实测

下表为每板最后一批的 32 个原始采样和两次快照之间的转换增量。片内计数器按配置换算，未对实际振荡器校准。

| 记录 | 转换增量 | 末批最小 / 平均 / 最大码 | 末批计数差，标称 µs |
|---|---:|---:|---:|
| [F407VE](../tests/hardware/results/f407ve-adc.json) | 3,360 | 1488 / 1490.21875 / 1496 | 3375 |
| [G474RC](../tests/hardware/results/g474rc-adc.json) | 3,200 | 1679 / 1690 / 1695 | 4281 |
| [H743ZI](../tests/hardware/results/h743zi-adc.json) | 3,200 | 1528 / 1528.25 / 1530 | 4170 |
