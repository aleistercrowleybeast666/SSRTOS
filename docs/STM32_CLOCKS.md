# STM32 静态时钟

时钟在构建时确定。硬件计数器和外设驱动使用同一份频率表。上电时先验证初始状态，设置稳压与 Flash 等待周期，启动请求的源并确认锁定，切换总线和系统时钟，最后核查读回值。启动等待有次数限制。启动失败不套用另一个频率继续运行。Protected 的预算计时器继续检查稳定字段。

## 从目标频率生成配置

```powershell
ss platform --mcu STM32F103C8T6 --json
ss clock solve --mcu STM32F103C8T6 --cpu-hz 72000000 --hse-hz 8000000
ss clock solve --mcu STM32F407VET6 --cpu-hz 168000000 --hse-hz 8000000 --vdd-min-mv 2700
ss clock solve --mcu STM32G474RET6 --cpu-hz 170000000 --tolerance-ppm 10000
ss clock solve --mcu STM32H743ZIT6 --source PLL_CSI --cpu-hz 128000000 --apb1-hz 16000000
```

选择外部晶体时填入频率。外接有源时钟额外指定 `--bypass`。未给源名时按 HSE 是否存在选择 PLL_HSE 或 PLL_HSI。也可指定 `HSI`、`HSE`、H743 的 `CSI` 或 `PLL_CSI`。设置 `--ahb-hz`、`--apb1-hz` 和 `--apb2-hz` 可以约束总线。求解按目标整数 Hz 精确匹配，按合法总线分频、较低 VCO 和较高 PLL 输入依次选择。不可解时报告冲突。手动配置允许使用具有非整数参考频率的 M，只要合成 VCO 和输出为整数 Hz。

命令只输出建议。将输出 `toml` 中的 `cpu_hz` 替换到 hardware.toml 顶层，并替换整个 `[clock]` 段及子表。勿把顶层字段拼入最后一个设备段。完整工程用 `ss validate 工程目录` 再核对引脚、设备、tick、预算及已有时序声明。用 `ss platform 工程目录 --json` 查看最终启动和读回表。手调预览可将不带外层键的 clock JSON 传给 `ss clock check --mcu 型号 --stdin --json`，自动求解也支持 `ss clock solve --mcu 型号 --stdin --json`。这些检查不会连接硬件。

| 已适配 IP | 所选 CPU 频率范围上限 | APB1 / APB2 上限 | 条件 |
|---|---:|---:|---|
| F103 中容量 | 72 MHz | 36 / 72 MHz | PLL 使用 HSI/2 时最高 64 MHz。HSE 可直连 PLL 或除 2。仅 Standard |
| F407 | 144 或 168 MHz | 42 / 84 MHz | 默认采用保守等待周期。只有板级供电下限明确达到 2700 mV 才选择高档 |
| G474 | 150 或 170 MHz | 同所选档 | Range 1。超过 150 MHz 启用 Boost。高于 80 MHz 的直接切换暂用 AHB 除 2 |
| H743 | 160 或 400 MHz | 45 / 45 或 100 / 100 MHz | 默认 VOS3。只有明确采用内置 LDO 的板可选 VOS1，AHB 上限分别 90 和 200 MHz |

`clock.options.vdd_min_mv` 是 F407 的供电下限声明。H743 只有核对板卡原理图和电源方案后才可给出 `--ldo` 或 `clock.options.confirm_ldo=true`。此声明会在确认 LDOEN 已开启且 BYPASS 关闭后提交 SCUEN，核查实际稳压状态。不会改变 LDO 和旁路选择。未声明时不写 PWR_CR3。未覆盖切换电源方案、超频、动态变频、VOS0 和引导程序遗留的工作 PLL。各型号实际额定值、温度和芯片修订条件仍由集成方核对。

`clock.options.tolerance_ppm` 表示集成方声明的 CPU 总体容差，包含振荡器与合成影响。输出 `assumed_cpu_hz` 为向外取整后的条件区间。已填写延时分析最小频率时不得高于该区间下限。没有声明就不推断精度。名义频率、容差假设、实际时序观测和严格上界分别记录。

## 证据与依据

[平台描述](../platform/stm32/clocks.toml)保留在主机工具侧。目标只带所用的步骤、读回表和已选驱动参数。[七个离线构建](../tests/engineering/clock-build.json)在四个系列上核对求解、手动复核、工程解析、ARM 镜像和篡改拒绝。见[求解测试](../tools/config/tests/clock.rs)和[旧配置回归](../tests/host/clock_tree.py)。这些高频方案均须在确认的硬件上复测，不继承历史 HSI 或其他 PLL 的实测结论。

| 芯片 | STM32 资料 |
|---|---|
| F103 | [数据手册](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf) · [RM0008](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101-stm32f102-stm32f103-stm32f105-and-stm32f107-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) · [PM0075 Flash](https://www.st.com/resource/en/programming_manual/pm0075-stm32f10xxx-flash-memory-microcontrollers-stmicroelectronics.pdf) |
| F407 | [数据手册](https://www.st.com/resource/en/datasheet/stm32f407ve.pdf) · [RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f4xx-reference-manual-stmicroelectronics.pdf) |
| G474 | [数据手册](https://www.st.com/resource/en/datasheet/stm32g474re.pdf) · [RM0440](https://www.st.com/resource/en/reference_manual/dm00355726.pdf) |
| H743 | [数据手册](https://www.st.com/resource/en/datasheet/stm32h743zi.pdf) · [RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) |
