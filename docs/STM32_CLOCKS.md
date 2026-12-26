# STM32 静态时钟

以下启动检查针对原生时钟适配。时钟在构建时确定。硬件计数器和外设驱动使用同一份频率表。上电时先验证初始状态，设置稳压与 Flash 等待周期，启动请求的源并确认锁定，切换总线和系统时钟，最后核查读回值。启动等待有次数限制。启动失败不套用另一个频率继续运行。Protected 的预算计时器继续检查稳定字段。

## 通用目标的复位时钟与内存

在[已适配的 Protected 起步配置](PROTECTED_PORTS.md)上也使用复位时钟。独占的 TIM2 或 TIM5 CH1 是预算比较源，实际频率必须与生成值一致。默认配置不允许应用重配 RCC、计时器、DMA 和 Cache。不能将已配置 PLL、另一核心已启动或安全域不同的环境直接代入。

通用目标不接管板级 PLL，要求启动时钟、总线和加载地址满足显式假设。以下是配置所用的标称值，未测量晶振精度。在引导程序改变时钟的板卡上，应先恢复约定状态或按实际情况移植启动代码。

- 按 ST 的 [H5 启动文件](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-h5/master/Source/Templates/system_stm32h5xx.c)、[U3 启动文件](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-u3/master/Source/Templates/system_stm32u3xx.c)，H5 取 HSI 64 MHz，U3 取 MSI 12 MHz。旧配置的 32 MHz 和 4 MHz 分别会导致 1 kHz 示例使用错误的重装值。遇到 `SS203` 需重新生成目标描述并比较两份 TOML。
- [L0 的 CMSIS 值](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-l0/master/Source/Templates/system_stm32l0xx.c)为 2,097,152 Hz。1 kHz 模板以名义 2,097,000 Hz 和 2,097 周期建模，整数分频带来约 72.5 ppm 差异，另有源时钟偏差。需要更高精度时须按产品时钟方案核算。[N6 的 Boot ROM](https://www.st.com/resource/en/user_manual/um3234-how-to-proceed-with-boot-rom-on-stm32n6-mcus-stmicroelectronics.pdf#page=32)有多种启动时钟情形。这里只接受交接时 CPU 为 64 MHz 的 RAM 加载假设，不能推断任意冷启动都满足。
- [RM0468 表 8](https://www.st.com/resource/en/reference_manual/dm00603761-stm32h723733-stm32h725735-and-stm32h730-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=141)给出 H72x/H73x 的 TCM 与 AXI 划分。未指定时，通用工程按 `0x24000000` 起的固定 128 KiB 生成。原工程如果用了更大的窗口，先核对板级选项，再决定是否扩大。配置编译器不会读写硬件选项字节。

| 在已有 `[target]` 内声明的 `tcm_axi_shared` | 可用 AXI 上限 | 顶层 `ram_bytes` 上限 |
|---|---:|---:|
| 不填或 3 | 128 KiB | 131072 |
| 2 | 192 KiB | 196608 |
| 1 | 256 KiB | 262144 |
| 0 | 320 KiB | 327680 |

字段值为板上已核对的两位选项编码。仅适用于通用 H72x/H73x。上限还受设备描述限制。`ss assess . --json` 的 `axi_sram` 区分固定窗口和板方声明。该声明随 `hardware.toml` 进入构建证据，独立于 CubeMX 自动生成字段的摘要。改动后必须重建并复核。

[原始重装值](../tests/engineering/reset-profiles-before.json)和[复验结果](../tests/engineering/reset-profiles.json)来自三个 Standard 最小工程。检查读取 `ss_arch_first` 的指令，追踪写入 `0xE000E014` 的常量，仅对记录的 ELF 有效。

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

## 外设与多路 PLL

主机安装的[选择器表](../platform/stm32/selectors.toml)定义共享组、合法源和硬件字段。[35 个字段、133 项选择编码](../tests/engineering/clock-fields.json)已用本地 ST CMSIS 与 HAL 常量做 ARM 编译期检查。选择器存在不表示相应外设已有可用协议驱动。示例将 H743 的三路 SPI、多个串口、FDCAN、SDMMC、USB 和 RTC 同时纳入时钟求解。

```powershell
@'
{
  "cpu_hz": 128000000,
  "source": "PLL_HSI",
  "options": {"lse_hz": 32768},
  "peripheral_hz": {
    "SPI1": 60000000, "SPI2": 60000000, "USART2": 64000000,
    "FDCAN1": 40000000, "SDMMC1": 32000000, "I2C1": 16000000,
    "USB": 48000000, "RTC": 32768
  }
}
'@ | ss clock solve --mcu STM32H743ZIT6 --stdin --json
```

这里的需求指外设内核时钟。SPI 的总线位率还要除以外设分频，UART 波特率另由 BRR 决定。对 ADC 异步选择器给出的需求是 ADC 公共分频前的频率，最终 ADC 时钟见 `rates.adc`。TIM 使用 APB 定时器时钟，保持 TIMPRE 默认行为。H7 的 APB3 和 APB4 分频暂跟随 APB1。相同硬件字段的多个实例只能选一个源。求解搜索有上限，复杂工程可逐个固定 APB 或分组时钟再求解。每次保存时再检查具体设备能力。

手动配置在 `[clock.options]` 中填写所需字段。以下片段按 H743 主源 HSI64 举例。

```toml
[clock.options]
enable = ["LSI", "HSI48"]
lse_hz = 32768
pll2 = {m=8,n=48,p=12,q=6,r=12}
pll3 = {m=16,n=60,p=10,q=5,r=15}
kernels = {SPI123="PLL2P", SPI45="PLL2Q", USART2="HSI", I2C123="PLL3R", SDMMC1="PLL2R", USB="PLL3Q", ADC="PLL2P", RTC="LSE"}
```

- `outputs` 给定主 PLL 支路的分频比。F407 使用 PLL1Q，G474 使用 PLL1P/Q，H743 使用 PLL1Q/R。F407 的 `i2s={m=8,n=192,r=4}` 必须与主 PLL 共用 M 和源。H7 的 PLL2、PLL3 共享源，独立选择 M、N 和启用的 P/Q/R。未实现小数 PLL。
- `enable` 可显式保留 LSI、CSI 或 HSI48。选择已有内部源时会自动启动。HSE 仅供外设时用 `aux_hse_hz` 和可选的 `aux_bypass`。LSE 需要显式声明 32768 Hz，PC14、PC15 必须未分配，旁路需 `lse_bypass=true`。RTC 只能选 LSE 或 LSI，遇到已有其他 RTCSEL 时启动拒绝，不写 BDRST。选择器配置不设置日期时间。
- `adc_div` 可手动约束 ADC 公共分频。默认 F1、F4 选满足 ADC 限制的 APB2 分频。G4/H7 使用同步分频，H7 高主频无法满足时可选 PLL2P 或 PLL3R 等异步源。H7 修订版可能有内部再分频。查阅 [ADC 指南](STM32_ADC.md)。
- 时钟树中的 SDMMC、SDIO 和 QUADSPI 指外设输入频率。保存工程后，在 SSStudio 时钟页或 `ss platform 工程 --json` 的 `clocks.storage_hz` 查看分频后的识别频率（ID）、数据频率（DATA）和串行 Flash 时钟（SCK）。这些数字按标称输入计算，向上取整至整 Hz。
- F4 SDIO 采用 [RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=1064) 的偶数分频。具名存储服务优先慢速 PIO，保留原复位配置的 12.8 MHz 输入、100 kHz 识别和 50 kHz 传输。48 MHz 的 PLL1Q 可与 USB 共享，分频 256 后是 187.5 kHz。集成方需检查应用能否及时服务 FIFO，尤其在四线、低主频和预算窗口切换时。旧单块读取保留复位配置的 48 MHz 输入。F407 对应外设输入不得高于 50 MHz，另检查 PCLK2 与卡端频率的关系。
- H7 SDMMC 使用 [RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=2442) 的非旁路 SDR 分频，默认识别与传输均不超过 200 kHz。[双卡](STORAGE.md#h7-双卡)共用 SDMMC 内核时钟选择器，各自配置 CLKDIV。具名 IDMA 卡可通过 [card_hz](STORAGE.md#sdmmc1-识别与传输分频) 单独提高数据时钟，并显式预留晶振偏差。驱动按分频后的卡时钟设置数据超时，复位后恢复启动分频。QUADSPI 的识别、存储和取消路径共享不超过 1 MHz 的分频，发现寄存器漂移仍会拒绝继续操作。
- 指定 USB 内核时钟需要恰好 48 MHz，G4 内置 CDC 仍使用 HSI48 和 CRS。时钟匹配没有验证板上 USB 精度或枚举。

[非复位时钟构建](../tests/engineering/mux-build.json)分别检验 ADC、串口、总线与 CAN 配置。还需在硬件上复核 PLL 锁定、备份域断电保持、切换时序、实际采样以及高速组合负载。构建诊断和周期报告只能按对应的硬件假设复用。

## 独立看门狗与窗口看门狗

这两种片内外设都可能引发**整颗 MCU 复位**。默认不启用，不修改选项字节。下面配置假定复位时处于软件启动模式、无引导程序预先占用、LSI 可用、未冻结计数器。真实上板前由集成方检查看门狗选项、低功耗、调试冻结、复位影响及喂狗间隔。不能在运行中关闭已经启动的看门狗。

```toml
# hardware.toml
[[devices]]
name = "IWDG"
settings = {init=1, prescaler=32, reload=999}

[[devices]]
name = "WWDG"
settings = {init=1, prescaler=8, reload=127, window=104}
```

- 必须启用权限与周期 tick。自动模式在平台处理 tick 时刷新，不依赖应用线程。只检测到 tick 进展，检测不到仍能处理 tick 的线程死锁。监视特定应用请用 `services.watchdog_ticks`、`watchdog_apps` 和 `ss_service_watchdog_feed`。软件心跳服务和硬件看门狗可独立启用。
- IWDG 使用 LSI，分频 4 至 256 的二次幂，重装 0 至 4095。标称周期为 `(reload+1) × prescaler / LSI`。不接管已有硬件窗口。WWDG 的标称周期为 `(reload-63) × 4096 × prescaler / PCLK`。F1/F4 允许分频 1、2、4、8，C031/C071/G071/G4/H7 还可至 128。H7 WWDG1 使用 APB3，本适配器的 APB3 频率等于 APB1。只在计数值严格大于 64 且小于窗口时写入。
- `ss platform 工程目录 --json` 输出标称周期和刷新窗口。自动模式至少保留两个标称 tick 机会。这个检查不涵盖温漂、LSI 实际快慢、上电到首次刷新、长中断屏蔽、休眠和故障恢复路径。整机时限必须另行审核。
- 有需求的应用可以声明端点 0 的 read，通过 `ss_driver_watchdog_status(id, &word)` 或 Rust `h.watchdog_status()` 读取 IWDG_SR 更新状态或 WWDG_CR 使能及当前计数。IWDG 不提供剩余计数。只有 Standard 可以显式设置 `manual=1` 并授予单一应用独占 write，使用 `ss_driver_watchdog_refresh_try(id)` 或 `h.watchdog_refresh_try()`。过早请求返回 WOULD_BLOCK。应用异常或暂停不会撤销已启动的硬件，需事先接受复位后果。Protected 下硬件刷新归平台，应用不能启动或延期。
- 实现和条件见[看门狗模型](../platform/stm32/src/watchdog.rs)、[编译检查](../tools/config/src/watchdog.rs)和[七个镜像](../tests/engineering/watchdog-build.json)。未进行真实超时或复位注入，实板结果 UNKNOWN。

## UTC 实时时钟

先由 `ss clock solve` 生成静态时钟，再在已有 `clock.options.kernels` 下指定 `RTC = "LSI"`。使用 32768 Hz 外部晶体时指定 `RTC = "LSE"`，在 `clock.options` 下添加 `lse_hz = 32768`，并确认 PC14、PC15 可用。LSI 采用标称频率，并不提供高精度计时。RTC 与调度 tick、预算计时彼此独立。

```toml
# hardware.toml
[[devices]]
name = "RTC"
settings = {init=1, allow_set=1}

# system.toml 对应的 [[apps]]
permissions = [{device="RTC", rights=["read","write"], exclusive=true}]
```

- 默认为只读。多应用只读时省略 `allow_set`，各自赋予 read。写时间需显式单一所有者、端点 0 独占 write 及周期 tick。上例为唯一读写者。备份域时钟已经选定且不相符时拒绝切换，不执行备份域复位。若另一固件留下未完成的校时、闹钟或不兼容格式，先在集成工程处理，不强制覆盖。
- `ss_driver_rtc_read_try(id, &seconds)` 和 `h.rtc_read_try()` 返回 UTC Unix 秒，范围 2000-01-01 至 2099-12-31，忽略闰秒，不推测本地时区。F1 读取高低计数器并复核上半字。PRLH、PRLL 只写，沿用已有计数要求原固件也使用相同纪元与 1 秒分频。其他三族要求 24 小时日历、同步影子寄存器、名义分频匹配，日期、周几和 BCD 有效，连续两组 TR、DR 一致。不同步或读取跨跳变时返回 WOULD_BLOCK。保留的日期有效也不能证明时间准确。
- `ss_driver_rtc_set_start(id, seconds)` 和 `h.rtc_set_start(seconds)` 提交校时。由同一线程轮询 `ss_driver_rtc_set_status(id)` 或 `h.rtc_set_status()`，等待期间应让出 CPU。不会保存用户指针。日历先申请 INIT，就绪后在同一阶段写分频、时间和日期，退出后等同步并读回，允许 0 至 2 秒前进。F1 直接写入计数、分频后等同步。最多八次未就绪轮询加一次日历提交，按已处理 tick 计数。时钟源和 tick 必须满足器件同步时间，不承诺写入瞬间精度。
- 停止时可退出尚未写入的 INIT。已提交的时间不会回滚，未静止不予重新授权，写保护恢复异常或同步长期失败时隔离。启动仅请求寄存器同步，不设置日期，也不清空备份数据。闹钟、唤醒、校准、后备电源切换等没有在此接口开放。
- [模型](../platform/stm32/src/rtc/tests.rs)、[2000 至 2099 的全部日期](../platform/stm32/src/rtc/calendar.rs)、[八个含撤销路径的复验镜像](../tests/engineering/rtc-revoke-build.json)、[CMSIS 布局核对](../tests/engineering/time-layout.json)。未接板，实物时钟走时、复位保持及写保护同步仍待验证。

## 从 CubeMX 迁移

```powershell
ss import-ioc .\board.ioc .\Demo --vdd-min-mv 2700 --json
ss import-ioc .\board.ioc .\Demo --vdd-min-mv 2700 --apply --review <预览给出的摘要>
```

仅在 F407 项目有相应的供电下限时使用上述示例数值。H743 高速档须单独确认 `--ldo`。晶体频率可以通过 `--hse-hz` 或 `--lse-hz` 补齐。若 IOC 未声明状态且没有匹配型号的输入和输出配对，在确认电路后使用 `--hse-mode crystal|bypass` 或 `--lse-mode crystal|bypass`。不从目标频率反推板上装了多少 MHz 的晶振。补充参数与已有字段冲突会拒绝，不执行 CubeMX 或导入 HAL 时间基准。

- 工具识别 F103 的 HSI/2、HSE 预分频和 PLLMUL，F407 和 H743 的 PLLP，G474 的 PLLR，H743 的 CSI 及第二、第三 PLL。核对已声明的总线、VCO、预算定时器时钟和 Flash 等待周期。整数 PLL 因子省略时只有唯一匹配解才给出提案，推导条件见 `clock_review.assumptions`。输入不唯一时可明确 `--pll-source HSI|HSE|CSI`。待选电源、源、分频或共享选择器有冲突时，不自动改用 HSI。
- `derived` 表示支持的字段可以复算。没有 SYSCLK 选择时保留已有工程时钟，检查 `incomplete` 及所有未映射项。显式选择 `--keep-clock` 时也要复核实际波特率、定时器和外设时钟。不要照搬旧 TIMINGR。外部补充声明进入预览摘要；应用时重复相同参数。
- [合成导入用例](../tests/engineering/ioc_fields.py) 使用 [ST 头文件核对过的选择常量](../tests/engineering/clock-fields.json) 检查 [35 处选择器的 133 项映射](../tests/engineering/ioc-fields.json)。这些是支持字段的合成样例，不代表覆盖每个 CubeMX 版本、板级供电或所有厂商扩展。

### C031、C071、G071

Standard 可同时使用 RTC 日历、IWDG 和 WWDG。C0 使用 CSR1 且不写 PWR 的 DBP 位。G071 使用 BDCR，临时开启 DBP 后恢复原状态。两者都在写入后重新锁定 RTC。不要同时开启另一套日历或看门狗管理程序。不能由这些软件检查推断备份电源有效，日历跨断电保持、晶振起振和真实的复位时间须按具体板卡确定。

[三份制品](../tests/engineering/compact-supervision.json)覆盖 12 / 48 / 64 MHz、LSI / LSE 及两种看门狗。运行 `python tests/engineering/compact_supervision.py` 可复核。加 `--previous` 复核[共享路径](../tests/engineering/supervision-post-compact.json)。两组均只构建和检查，避免将这些会启动看门狗并设置日期的示例直接烧入带有实际业务的设备。

### 导入 RTC 与看门狗

`RCC.RTCClockSelection` 与显式系统时钟一起导入。启用 RTC 时核对 LSI 或 LSE、分频和 24 小时格式。日历、闹钟和备份域数据留在原处。允许写入必须重新配置并授予专属权限。F103 的秒计数和其他型号的日历不可直接混用。

`IWDG.Prescaler`、`IWDG.Reload`、`WWDG.Prescaler`、`WWDG.Counter` 和 `WWDG.Window` 可映射到对应硬件参数，H743 的 IWDG1、WWDG1 作为别名识别。默认只预览。选择启用后，系统按实际时基检查窗口，未填写项会列出采用的默认值。禁止用导入的早期预警 ISR 或 IWDG 窗口替代现有心跳。重新导入时会保留原已激活模式并比较改动。板上启用前核对选项字节、容差和最长响应间隔，启动后可能只有复位才能关闭。

## 内部低功耗定时器

G474 LPTIM1 和 H743 LPTIM1..5 可用独占内部计数。H7 的 3、4、5 共用 LPTIM345 时钟选择器，每个实例保留自己的预分频、IRQ 与复位。未设选择器时使用对应总线默认值。可在时钟树中给 LPTIM1 请求 32000 Hz，核对实际选中 LSI。若使用外部低速晶体，需要匹配板载晶体、电源及备份域设置。LSI 的名义频率不提供墙钟精度保证。

| 芯片 | LPTIM IRQ | 计数范围 | 停止路径 |
|---|---|---|---|
| G474 | 1 对应 49 | 2..65536 | 屏蔽 NVIC、单独 RCC 复位、清 pending、关运行和睡眠门 |
| H743 | 1 对应 93，2..5 对应 138..141 | 同上 | 同上，保留共享时钟源 |

常规 Sleep 可保留工作实例的外设门。Tickless 模板可用无通知的锁存模式，唤醒和租期判定受 OS 时基与再次调度约束，不承诺唤醒延迟。未实现 Stop / Standby、异步外部计数、输出波形或低功耗功耗值保证。复位和清标志策略参考 [G4 勘误](https://www.st.com/resource/en/errata_sheet/dm00500968-stm32g471xx473xx474xx483xx484xx-device-errata-stmicroelectronics.pdf#page=23)、[H7 勘误](https://www.st.com/resource/en/errata_sheet/dm00368411-stm32h742xi-g-and-stm32h743xi-g-device-limitations-stmicroelectronics.pdf#page=35) 及 [AN4865](https://www.st.com/resource/en/application_note/an4865-lowpower-timer-lptim-applicative-use-cases-on-stm32-mcus-and-mpus-stmicroelectronics.pdf#page=11)。详见[使用示例](STM32_DRIVERS.md#低功耗定时器)。

### LPUART1 和低波特率

G474 的 LPUART1 默认取 PCLK1，H743 默认取 PCLK4。也可在 `[clock.options.kernels]` 选择 `LPUART1 = "LSE"` 并在 options 确认 `lse_hz = 32768`。LSE 作为外设源不改变 CPU 时钟。使用 9600 baud 时预分频 1、BRR 为 874，来自四舍五入的 256 × 32768 / 9600。不能在该时钟下要求 115200 baud。求解检查分频后内核时钟与波特率的比值 3 至 4096、BRR 范围 0x300 至 0xFFFFF 以及量化偏差不超过 2%。实际晶体容差和链路双方误差仍需集成方核查。见 [ST RM0440](https://www.st.com/resource/en/reference_manual/dm00355726.pdf#page=1789) 和 [RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 的 LPUART 章节。

在 G4/H7 的 USART、UART、LPUART 设备 settings 中可指定 `prescaler`，取 1、2、4、6、8、10、12、16、32、64、128、256。省略时普通串口保持除 1，低功耗串口选可用的最小分频。例，64 MHz、9600 baud 的 LPUART1 使用除 2 和 BRR 853333。IOC 中 ClockPrescaler 值会导入。LPUART1 不提供 8 倍过采样和 LIN。低速时钟的启动确认有采样上限，恢复路径未就绪时返回 WOULD_BLOCK。只配置静态时钟，不承诺 STOP 模式唤醒。

## WFI 空闲时的 APB 时钟

SSStudio 在硬件页提供“空闲时钟”。默认关闭管理，不改动旧工程的低功耗时钟位。启用后在 `hardware.toml` 生成可选表。下例为 H743，假设项目没有使用 TIM12，外部代码需要 SPI6 和 UART8。

```toml
[sleep_clocks]
gate_unused = true
keep = ["SPI6", "UART8"]
gate = ["TIM12"]
```

- `keep` 显式保留，`gate` 显式关闭。启用 `gate_unused` 会对[已建模的 APB 子集](../tools/config/src/clock/sleep/map.rs)中未分配且未要求保留的控制器关闭睡眠时钟。若只需要精确指定，使用 `gate_unused=false`。
- 始终为该子集内的设备声明、应用别名目标、厂商后端和保留的预算定时器保留时钟。即使设备未初始化也按已声明处理。关闭这些时钟、未知控制器、跨列表重复配置均报 SS221。仅通过外部应用代码启用的资源无法自动推断，集成方需加到 keep。
- 启动阶段写入 RCC 的 LPENR 或 SMENR 并回读，`ss platform <工程目录> --json` 的 `sleep_clocks` 列出计划，`ss verify` 复核最终映像。没有额外的调度器路径或用户态 RCC 接口。低功耗计时器和唤醒源还需要匹配的源时钟与 IRQ 配置，保留睡眠时钟本身不会创建唤醒事件。
- 覆盖 F401/F405/F407/F411/F415/F417、G474、H743、C031/C071 和 G071 的已建模 UART、SPI、I²C、TIM、LPTIM。F103 没有该适配。保持 SRAM、DMA、Cache、Flash、电源域和 CPU 时钟配置不变。未进入 STOP 或 Standby。此功能与 Standard 的空闲节拍抑制分开配置，Protected 的周期预算要求保持原样。

[生成器](../tools/stm32/sleep.py)用本机 CMSIS 设备头交叉检查运行与睡眠寄存器的偏移、门控位和实例名。参见 [12 份输入摘要及许可说明](../tests/engineering/sleep-map.json)、[8 份 ARM 制品与负例](../tests/engineering/sleep-build.json)、[F4 参考手册](https://www.st.com/resource/en/reference_manual/dm00031020-stm32f4xx-reference-manual-stmicroelectronics.pdf)和 [C0 参考手册](https://www.st.com/resource/en/reference_manual/dm00781702.pdf)。未启动的设备可能本来就不消耗时钟功率。实际电流、唤醒延迟、首帧完整性和外设跨 WFI 的连续性需要按具体板卡和应用负载测量。
