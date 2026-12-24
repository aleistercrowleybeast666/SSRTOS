# ADC 常规序列

在 F1、F4、G4、H7 的已有单通道配置中，单次采样仍可用原 `ss_driver_adc_read`。扩展实例和多通道使用 `scan=1`。软件模式每次轮询最多取一个样本，再请求下一通道。其间隔由调用时机决定。启用 `dma_rx=1` 后，一次请求采集一组硬件常规序列。模数转换器、量程和外部电路的准确性由项目验证。

| 配置族 | 建模的单端 ADC | 分辨率 | 内部参考 | 限制 |
|---|---|---|---|---|
| C031、C071 | 1 | 6、8、10、12 | ADC1 通道 10 | Standard，3.5 到 16 MHz，需 `scan=1` |
| G071 | 1 | 6、8、10、12 | ADC1 通道 13 | Standard，3.5 到 16 MHz，需 `scan=1` |
| F103C8 | 1、2 | 12 | ADC1 通道 17 | ADC2 无独立 DMA 请求，PCLK2 分频后不超过 14 MHz |
| F407VE | 1、2、3 | 6、8、10、12 | ADC1 通道 17 | PCLK2 分频后不超过 30 MHz |
| G474RE | 1 到 5 | 6、8、10、12 | ADC1、3、4、5 通道 18 | 同步或显式异步分频，不超过 42.5 MHz |
| H743ZI | 1、2、3 | 10、12、14、16 | ADC3 通道 19 | 同步或显式异步分频，不超过 20 MHz，转换时钟另受硅修订影响。DMA 暂存仅在 AXI SRAM |

引脚按具体封装和板级保留项筛选。H743 用正输入 `INP`，不切换模拟开关，不启用差分。功耗、参考稳定、源阻抗、采样时间和绝对精度由板级设计确认。参考 [ST 的 ADC 应用说明 AN2834](https://www.st.com/resource/en/application_note/an2834-how-to-get-the-best-adc-accuracy-in-stm32-microcontrollers-stmicroelectronics.pdf)。不同时承诺注入组、多 ADC 同步、过采样、连续循环及模拟看门狗。

## 片内温度、VBAT 和混合序列

启用 `init=1,scan=1`。选择内部输入后，在同一应用中给每个实际通道独占读权限。下表中的数字是通道号。空项表示本配置没有此路径。

| 配置 | ADC | temperature | vbat | vrefint |
|---|---|---:|---:|---:|
| F103 | 1 | 16 | — | 17 |
| F401、F405、F407、F415、F417 | 1 | 16 | 18 | 17 |
| F411 | 1 | 18 | 18 | 17 |
| G474 | 1 | 16 | 17 | 18 |
| G474 | 3 | — | 17 | 18 |
| G474 | 4 | — | — | 18 |
| G474 | 5 | 4 | 17 | 18 |
| H743 | 3 | 18 | 17 | 19 |
| C031、C071 | 1 | 9 | — | 10 |
| G071 | 1 | 12 | 14 | 13 |

* 默认先按引脚次序，再依次附加已选的温度、VBAT 和 VREFINT。使用 `rank_chN` 时，必须为每个内外通道各指定一次，从 1 连续编号。SSStudio 在“实例参数”里可以调整顺序。更改采集项后再核对应用的解析顺序。
* 例如 F407 上 PA1 配置为 ADC1_IN1，`settings={init=1,scan=1,temperature=1,vrefint=1,rank_ch17=1,rank_ch1=2,rank_ch16=3,sample_ch1=3}`。授权通道 1、16、17。返回的六个字节依次是内部参考、PA1、片内温度的三个小端原始值。无须启用 DMA 或发起三次请求。
* 内部通道固定使用最长采样时间。结果没有换算为电压或摄氏度。应用依据具体芯片的校准表、VDDA 及分压比换算。启用 `vbat=1` 会保持分压通路接通，需评估电池负载。F411 上 VBAT 和温度共用通道，VBAT 也不能与共用使能位的 VREFINT 同时开启，见 [ST 的 F4 驱动](https://github.com/STMicroelectronics/stm32f4xx-hal-driver/blob/master/Src/stm32f4xx_hal_adc.c)。
* G474 分别在 ADC12、ADC345 组第一台转换器开启前设置整组所需的内部路径。组内各 ADC 保持各自的请求、序列和通道权限，见 [G4 LL](https://github.com/STMicroelectronics/stm32g4xx-hal-driver/blob/master/Inc/stm32g4xx_ll_adc.h)。
* [配置映射](../platform/stm32/analog.toml)与[本地 LL 宏核对](../tests/engineering/analog-sources.json)可用 `python tools/stm32/analog.py --local <本地资料索引>` 重放。宏核对涵盖通道号、使能位和稳定时间。实例限制还需人工复核。[8 份 ARM 交叉构建结果](../tests/engineering/adc-internal-build.json)复核了最终映像中的序列、通道掩码和分组使能。实板使用前请确认内部输入的稳定性、分压器负载和换算结果。

## G474 示例

以下片段加入 `hardware.toml`。本例使用默认顺序，跟随 `pins`，最后附上 VREFINT。共 1 到 16 个不重复的通道。默认 12 位和最长采样时间。`sample_code` 是对应芯片 SMPR 的 0 到 7 编码，内部参考始终采用最长档。

```toml
[pins]
PA0 = "ADC1_IN1"
PA1 = "ADC1_IN2"

[[devices]]
name = "TIM3"
settings = {init=1, trgo=1, one_pulse=1, period_us=1000}

[[devices]]
name = "ADC1"
pins = ["PA1","PA0"]
settings = {init=1, scan=1, dma_rx=1, trigger_tim=3, vrefint=1, sample_code=6, sample_ch1=4, sample_ch2=5, resolution=12}
```

在 `system.toml` 同一应用中声明权限。无触发需求时去掉 TIM3 与 `trigger_tim`。软件模式还需同时删除 `dma_rx` 和对应的 `dma` 权限。

```toml
permissions = [
  {device="TIM3", rights=["manage"], exclusive=true},
  {device="ADC1", first=1, last=2, rights=["read","dma"], exclusive=true},
  {device="ADC1", first=18, last=18, rights=["read","dma"], exclusive=true},
]
```

1. 调用 `ss_driver_adc_scan_start(SS_DEVICE_ADC1,25u,&generation)` 或 `HANDLE_ADC1.adc_scan_start(25)`。超时以 OS tick 为单位，最大一秒。预留触发和轮询的时间。
2. 触发模式下，成功提交后调用 `ss_driver_timer_run(SS_DEVICE_TIM3,1u)` 或 `HANDLE_TIM3.timer_run(true)`。触发来自单脉冲结束的更新事件，软件装载参数时屏蔽这一来源。若取消，在重新布置序列前停止仍在计数的定时器。
3. 原线程用 `ss_driver_bus_poll_try` 或 `bus_poll_try` 取回，以 `SS_WOULD_BLOCK` 表示尚未完成。每个码是两个小端字节。示例成功时长度为 6，依次对应通道 2、1、18。失败不发布部分样本。主动取消使用 `ss_driver_bus_cancel` 或 `bus_cancel`。

[编译试验](../tests/engineering/scan_build.py)覆盖四组地址与触发配置。模型检查序列打包、缺少授权、过载、校准超时、定时器装载、DMA 完成与转换结束的先后顺序。安全恢复保留共享 ADC 时钟，禁止通过整组复位影响同一分组的其他实例。硬件触发时刻、转换结果和 Cache 行为待接线后验证。

## C031、C071 和 G071

SSStudio 在打开 ADC 初始化时自动选择规则组扫描。添加外部引脚、勾选需要的参考电压，按预览中所列通道逐项授予同一个应用独占读权限。DMA 请求还需 `dma` 权限。一个通道也使用相同的 start / poll / cancel 接口。选择 `sample_code` 或 `sample_chN` 时可直接看到对应的采样周期。三个目标的编码 0 至 7 分别为 1.5、3.5、7.5、12.5、19.5、39.5、79.5、160.5 周期，内部参考固定使用 7。

* 默认用同步 PCLK 除以 2，频率过高时由静态计划选择除以 4。手工选择除以 1 时要求 APB 不分频，板级输入应满足占空比要求。显式选择 `clock.options.kernels.ADC` 后走异步路径，可选 SYSCLK、C0 的 HSIKER、G071 的 HSI 或 PLL1P。用 `adc_div` 指定合法分频。3.5 到 16 MHz 是这版驱动采用的范围，低速模拟模式和更高 ADC 时钟未纳入。
* 软件扫描按声明次序逐项确认通道切换，可分别使用全部八种采样时间。DMA 用固定方向位图，或对不超过八项且全部为 IN0 至 IN14 的序列使用可编程序列。包含更高通道或超过八项时，通道号必须严格递增或递减。参考也计入排序。DMA 最多两种采样时间。对 C0 的 IN19 至 IN22，当前不使用未经核对的 SMPSEL 扩展位，整组使用相同时间。
* 例如 C071RBT6 的 PA4、PA1 和 VREFINT 使用 `pins=["PA4","PA1"]`、`settings={init=1,scan=1,dma_rx=1,sample_code=5,vrefint=1}`。按 4、1、10 三项授权。C031C6T6 的 PB12、PB0 和 VREFINT 对应 22、17、10，使用 `sample_code=7`。是否有足够的 Flash 容量以最终链接为准。
* 对照 [C0 LL](https://github.com/STMicroelectronics/stm32c0xx-hal-driver/blob/main/Inc/stm32c0xx_ll_adc.h)、[G0 LL](https://github.com/STMicroelectronics/stm32g0xx-hal-driver/blob/289ef6c8ff0922878e99d253f29be76851f8f28e/Inc/stm32g0xx_ll_adc.h) 和本地 CMSIS 设备定义。[四份 ARM 制品](../tests/engineering/compact-adc.json)与[原四组平台回归](../tests/engineering/scan-post-compact.json)记录构建条件。实物仍需确认采样稳定、通道切换、TIM3 触发、满量程与取消后再启动。

## 从 IOC 导入常规序列

`ss import-ioc input.ioc --json` 的 `adc_sequences` 中按 Rank 列出通道、采样编码、分辨率、触发源和是否激活。后缀如 `-9#ChannelRegularConversion` 是一组记录的键，不能用作转换次序。共享信号如 `ADCx_IN10` 需要引脚复用与实例配置能确定唯一的 ADC。C0/G0 明确采用固定顺序时可按 SelectedChannel 和扫描方向还原。候选通道与可编程 Rank 不一致、多输入缺少可判定顺序、序列不连续、分压冲突、不支持的触发和差分等配置在显式启用时给出冲突。内部信号按 `ADC_CHANNEL_TEMPSENSOR`、`ADC_CHANNEL_VBAT`、`ADC_CHANNEL_VREFINT` 识别，G474 也接受与实例一致的 `ADC_CHANNEL_TEMPSENSOR_ADC1` 和 `ADC_CHANNEL_TEMPSENSOR_ADC5`。内部信号穿插在外部输入中时自动生成完整序号表。

`sample_chN` 的 N 为外部通道号。它按各系列采样表覆盖 `sample_code`，例如 F407 的 `ADC_SAMPLETIME_56CYCLES` 对应 `sample_ch10=3`。同一芯片不同 ADC 的独立分频目前要求数值一致。TIM3 触发需显式单脉冲、更新 TRGO、可换算的时基和 ADC 的 DMA 接收。导入不写入访问授权。核对应用权限后构建，见[每通道采样制品检查](../tests/engineering/scan-rank-build.json)。新编码与旧配置表不能交叉替换，升级时重建整份映像。
