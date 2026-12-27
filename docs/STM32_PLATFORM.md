# STM32 平台插件和时钟

[开发入口](README.md) · [移植契约](PORTING.md) · [当前验收](acceptance/MATRIX.md) · [实板对照](acceptance/BOARD_CHANGES.md)

## 先选能力，再选引脚

在 SDK 环境运行下列命令，SSStudio 和 VS Code 也通过同一个 `ss` 读取数据。

```powershell
ss platform --json
ss platform --mcu STM32G474RCT6 --json
ss new lab minimal --mcu STM32G474RCT6
ss platform lab --json
ss validate lab --json
ss build lab --json
ss verify lab --json
```

`data.chip` 给出封装、目标 ABI、内存和中断表大小。`memory` 按 MCU 给出存储区，`peripherals` 给出已建模的 IP、引脚及中断。`budget_timer` 是平台保留资源，`reference_target` 只表示参考型号。`board_evidence` 默认为 UNKNOWN，必须用具体板卡、接线、配置、构建与读回记录确认。只给出 MCU 的查询没有工程时钟计划，用项目路径才返回 `clocks` 和 `initialization`。未安装适配器时返回 SS220。

### 平台维护者的接口

| 入口 | 维护责任 |
| --- | --- |
| [plugin.toml](../platform/stm32/plugin.toml) 和 [注册表](../tools/config/src/platform.rs) | schema 1，插件 ID、工具链、导入器、调试器、启动和链接文件、系列数据库、时钟和参考范围。PC 端编译进 SDK，拒绝工程指定插件代码路径。 |
| [chip.rs](../tools/config/src/chip.rs) 和 [外设库](../platform/database) | 型号映射到系列适配器与封装限制。复用外设 IP，同时按封装裁剪引脚。无 MPU、预算比较源或相应移植时拒绝 Protected。 |
| [时钟解算](../tools/config/src/clock.rs) 和 [寄存器生成](../tools/config/src/clock/plan.rs) | 工程只交付输入源、倍分频、电源范围和等待周期。后端独占寄存器地址和掩码。 |
| [平台实现](../platform/stm32/src) 和 [构建选择](../tools/cli/src/gen/selection.rs) | 编译所选官方外设代码，启动与官方驱动进入可信边界。MCU 上无插件加载器。社区包使用应用权限。 |
| [ARM 适配](../arch/arm) 与 [制品检查](../tools/verify/src/lib.rs) | 链接脚本、向量、配置表、装载段和计数单位与所选工程一致。启动代码以只读表操作硬件。 |
| [台架](../tests/hardware/runner.py) | 显式指定探针和板卡，编程前复核 ELF、身份、容量、保护状态与允许范围。此处的实板流程使用 CMSIS-DAP，其他连接不能沿用其结论。 |

新增封装先复用系列数据库并定义封装、容量、存储区及 IRQ 差异。若时钟或 IP 版本不兼容，新增对应的适配代码和静态反例后再声明能力。`ss port` 仍用于新架构审查。扩展名、IOC 中出现的型号、相同的 CPU 内核都不足以自动获得驱动和保护支持。现有 F103C8 使用复位 HSI 的 Standard，需省略 `[clock]`。

## 静态时钟

省略 `[clock]` 使用原复位 HSI 和总线配置。以下为 G474RC 的 PLL 示例。在 `hardware.toml` 顶层设置 `platform` 和 `cpu_hz`，在独立表中填写其余参数。

```toml
platform = "stm32"
cpu_hz = 80000000

[clock]
source = "PLL_HSI"
pll = { m = 4, n = 40, div = 2 }
ahb_div = 1
apb1_div = 4
apb2_div = 2
voltage_scale = 1
flash_wait_states = 3
```

`source` 接受 HSI、HSE、PLL_HSI、PLL_HSE。直通源省略 `pll`。外部源必须显式填 `hse_hz`，有源时钟输入才配置 `bypass = true`。外部源占用 G4 的 PF0/PF1 或 F4、H7 的 PH0/PH1。本轮未验证板载外部晶振，先核对板卡电路、晶振范围和供电再启用。内核不提供动态变频。

PLL 输出为输入除以 M、乘 N、再除以 div，F4/H7 选 P，G4 选 R。F4、G4 上 CPU 取 HCLK。H7 上 D1CPRE 固定为 1，CPU 取 SYSCLK，AHB 再分频。SysTick 跟随 CPU，TIMPRE 使用常规规则。APB 分频为 1 时定时器使用 PCLK，否则取两倍 PCLK。TIM5 与 TIM2 取 APB1，TIM1 取 APB2。预算计数单位是 `budget_hz / tick_hz`，SysTick LOAD 是 `systick_hz / tick_hz - 1`，均要求整除。平台声明比较中断，F4、H7 和带 TIM5 的 G4 端口使用 TIM5_CH1、IRQ 50。G431、G441、G471、G491、G4A1 选 TIM2_CH1、IRQ 28。Protected 不能另行分配对应定时器和中断。

| 参考配置 | M/N/div | CPU / AHB / APB1 / APB2 MHz | TIM5 MHz | 电源档 / 等待周期 | 适用限制 |
| --- | --- | --- | ---: | --- | --- |
| F407VE | 8/192/4 | 96 / 96 / 24 / 48 | 48 | 1 / 4 | 保守限制 SYSCLK ≤144 MHz，APB1/2 ≤42/84 MHz。参阅 [RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和 [F407VE 数据表](https://www.st.com/resource/en/datasheet/stm32f407ve.pdf#page=83)。 |
| G474RC | 4/40/2 | 80 / 80 / 20 / 40 | 40 | 1 / 3 | Range 1 正常模式，限制至 120 MHz。参阅 [RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和 [G474RC 数据表](https://www.st.com/resource/en/datasheet/stm32g474rc.pdf)。 |
| H743ZI | 16/64/2 | 128 / 64 / 32 / 32 | 64 | 3 / 1 | 保留板卡供电模式，检查 VOSRDY。限制 SYSCLK ≤160 MHz，AHB ≤90 MHz，APB ≤45 MHz。参阅 [RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h743-and-stm32h753-arm-cortex-m7-32bit-mcu.pdf#page=160)。 |

F407 CAN1 的 500 kbit/s 只支持 APB1 为 16 或 24 MHz。驱动按该总线频率设置分频，不能拿 TIM5 输入时钟代替 APB1。配置检查和驱动分别拒绝未实现的分频组合。[外部收发](../tests/alpha/FIELD30.md)和[持续运行](../tests/alpha/MONITOR.md)按各自固件、频率与负载记录。

这些限制针对当前适配器。配置不一致、等待周期不足或设备尚无相应频率适配时，构建报告 SS203、SS220 或 SS221。自定义计划不能用 QEMU 代替物理时钟，返回 SS512。启动按表有界轮询，等待失败停在 `0x900 + 步序`，最终读回不符为 `0x940`。Protected 每次系统节拍复核静态计划，检测到变化进入故障路径。外部时钟停振可能同时停止 CPU，软件检查不能替代外部独立监测。未启用自定义表时仍采用原 HSI 启动路径。

## 重放与复验

```powershell
python tests/host/clock_tree.py --elf
python tests/host/budget_timer.py --elf
python tests/acceptance/physical.py
python tests/acceptance/physical.py --file tests/acceptance/validation/clock-m7.json
python tests/hardware/clock_bench.py g474rc quota --pll
ss build target/clock/pll/g474rc-quota --json
ss verify target/clock/pll/g474rc-quota --json
```

前两项在临时工程中改写一次性 ELF，验证错误时钟表和被替换的预算向量会被独立核查拒绝。第三、四项重放已归档的读数。最后三行生成并构建台架工程，不会连接探针。去掉 `--pll` 得到 `hsi` 路径。`core` 与 `timer` 用 Standard，`quota` 用 Protected。确认目标已隔离并允许覆盖内部 Flash 前 128 KiB 后才按[上板流程](../tests/hardware/README.md)选择探针、烧录并观察。PLL 观察需 `--halt-check`，会短暂停核两次，计费样本在观察前已经封存。核对的是寄存器与进展，绝对频率未用外部计量设备标定。

| 目标 | HSI / PLL 下每 2 ms 的计数 | HSI / PLL 实测最大结算超额（计数） | PLL 片内定时器 |
| --- | --- | --- | --- |
| F407VE | 32,000 / 96,000 | 2,272 / 1,594 | TIM2，177 轮 |
| G474RC | 32,000 / 80,000 | 1,691 / 886 | TIM1，176 轮 |
| H743ZI | 128,000 / 128,000 | 6,085 / 3,682 | TIM1，132 轮 |

三种板卡在本组各有 5 个通过的受测镜像。表中 M4 的 TIM2、TIM1 采用[当前两份镜像的重测](../tests/acceptance/validation/clock-current.json)。原样本分别推进 120、121 轮，镜像有字节变化后单独保留。每个计费镜像记录首 512 次调度，共 3,072 段。最大超额包括路径和插桩开销，仅描述受测场景。片内 PWM 比较未路由到引脚，未测外部波形。其他时钟配置的实板读回和完整程序摘要见 [M4 实板数据](../tests/acceptance/validation/clock-m4.json)与 [M7 实板数据](../tests/acceptance/validation/clock-m7.json)。

H7-TIM1-1 在 H743 的 PLL 加外设组合上复现两次。RCC 已切到 PLL1，驱动入口仍强制复位 HSI，启动停在 `0x801`，SysTick LOAD 为零。现在在使能外设前重读所选时钟表，默认 HSI 仍走原检查。主机回归覆盖空表和寄存器漂移。TIM1 镜像由 `be77a0b6` 换成 `9184e813`，读回 LOAD 127999，计数推进 132 轮。无外设核心镜像保留当次构建身份。H7-SWD-1 的首次 HSI 观察超时，丢弃该次采样，未重烧，同一镜像再次观察通过。参见[失败现场与无效样本](../tests/acceptance/validation/clock-incidents.json)。这两件事均不能解释此前长时间计数回退。

## G474RE 保留启动程序的应用区

带常驻引导程序的 STM32G474RET6 可在 `hardware.toml` 顶层设置 `flash_offset_bytes = 32768` 与 `flash_bytes = 229376`。示例把应用限制在 `[0x08008000, 0x08040000)`。前者是从物理 Flash 首址算起的保留长度，后者仅为应用容量。二者均须是正的 4 KiB 整数倍，和不得超出标称 512 KiB。不设置偏移时沿用复位地址和原有校验。

首版限平坦 Standard，禁用内置 FLASH 服务。配置、链接、ELF 载入段、向量表、HEX 及 BIN 起点须一起核对。引导方负责恢复预期的时钟、系统控制和中断状态，使用应用向量中的 MSP 和入口。`ss test` 的 CPU 代理没有对应的启动程序。`ss flash` 的默认整板流程拒绝应用区镜像，交付应走经板方认可的应用升级流程，不能按原地址烧写裸 BIN。此字段不负责启动程序、回滚、签名或掉电验证。配置器的范围检查不隔离有特权的应用代码。

### STM32 平坦工程中的浮点数学库

对 F407、G474 和 H743 原生端口的静态 Standard 工程，可在 `[build]` 中显式填写 `libm = true`。要求关闭 MPU、动态应用和故障恢复。该选项仅供普通线程代码，禁止从中断或内核调用。默认关闭，原有工程的链接命令保持不变。

构建器从本机 Arm GNU 工具链选择匹配 CPU 和浮点 ABI 的 Newlib `libm.a`，链接顺序为运行时、`-lm`、`-lgcc`。构建器只提供静态的按线程区分的 `__errno` 存储，不添加 libc、堆或文件接口。仅可使用没有额外依赖的函数。`tests/engineering/math_link.py` 覆盖 `sinf`、`cosf`、`atan2f`、`sqrtf` 和 `lroundf`。链接成功无法证明数值精度、运行时间或栈余量。交付固件时应保存编译器版本、对应数学库的校验值及原许可，SSRTOS 的 MIT 许可不取代工具链的第三方条款。
