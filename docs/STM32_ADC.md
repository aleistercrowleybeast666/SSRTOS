# ADC 常规序列

在 SSRTOS 中，单次采样仍可用原 `ss_driver_adc_read`。扩展实例和多通道使用 `scan=1`。软件模式每次轮询最多取一个样本，再请求下一通道。其间隔由调用时机决定。启用 `dma_rx=1` 后，一次请求采集一组硬件常规序列。模数转换器、量程和外部电路的准确性由项目验证。

| 配置族 | 建模的单端 ADC | 分辨率 | 内部参考 | 限制 |
|---|---|---|---|---|
| F103C8 | 1、2 | 12 | ADC1 通道 17 | ADC2 无独立 DMA 请求，PCLK2 分频后不超过 14 MHz |
| F407VE | 1、2、3 | 6、8、10、12 | ADC1 通道 17 | PCLK2 分频后不超过 30 MHz |
| G474RE | 1 到 5 | 6、8、10、12 | ADC1 通道 18 | 同步或显式异步分频，不超过 42.5 MHz |
| H743ZI | 1、2、3 | 10、12、14、16 | ADC3 通道 19 | 同步或显式异步分频，不超过 20 MHz，转换时钟另受硅修订影响。DMA 暂存仅在 AXI SRAM |

引脚按具体封装和板级保留项筛选。H743 用正输入 `INP`，不切换模拟开关，不启用差分。功耗、参考稳定、源阻抗、采样时间和绝对精度由板级设计确认。参考 [ST 的 ADC 应用说明 AN2834](https://www.st.com/resource/en/application_note/an2834-how-to-get-the-best-adc-accuracy-in-stm32-microcontrollers-stmicroelectronics.pdf)。不同时承诺注入组、多 ADC 同步、过采样、连续循环及模拟看门狗。

## G474 示例

以下片段加入 `hardware.toml`。顺序跟随 `pins`，最后附上可选的 VREFINT。共 1 到 16 个不重复的通道。默认 12 位和最长采样时间。`sample_code` 是对应芯片 SMPR 的 0 到 7 编码，内部参考始终采用最长档。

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

## 从 IOC 导入常规序列

`ss import-ioc input.ioc --json` 的 `adc_sequences` 中按 Rank 列出通道、采样编码、分辨率、触发源和是否激活。后缀如 `-9#ChannelRegularConversion` 是一组记录的键，不能用作转换次序。共享信号如 `ADCx_IN10` 需要引脚复用与实例配置能确定唯一的 ADC。多输入缺少 Rank、序列不连续、分压冲突、非支持触发和差分等配置在显式启用时给出冲突。

`sample_chN` 的 N 为外部通道号。它按各系列采样表覆盖 `sample_code`，例如 F407 的 `ADC_SAMPLETIME_56CYCLES` 对应 `sample_ch10=3`。同一芯片不同 ADC 的独立分频目前要求数值一致。TIM3 触发需显式单脉冲、更新 TRGO、可换算的时基和 ADC 的 DMA 接收。导入不写入访问授权。核对应用权限后构建，见[每通道采样制品检查](../tests/engineering/scan-rank-build.json)。新编码与旧配置表不能交叉替换，升级时重建整份映像。
