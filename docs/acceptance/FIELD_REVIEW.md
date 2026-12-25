# 四板工程复核与历史偏差处置

2026-12-23 · 试验基线 `bad8383` · [逐板重算](../../tests/engineering/observations.json) · [原四板日志](../../tests/alpha/results/soak-night.json) · [原判据和结果](../../tests/alpha/NIGHT.md)

## 当前结论

**四块板的轮次符合本次静态时钟配置的工程预期。** H7、A、B 有完整的 12 小时分组证据。C 的轮次也合格，但缺失 10 组，连续性仍为 UNKNOWN。四板可核对的启动计数都未变化，监督任务漏期为 0。既有日志和原判据未改，未重新上板。

| 板 | 标称 CPU | 首末净轮次 | 相对 540,000 轮 | 在线首末组偏差 | 旧结论 | 轮次 / 可见调度 | 可用组 | 连续性 |
|---|---:|---:|---:|---:|---|---|---:|---|
| F4-A | 96 MHz | 539,382 | −0.1144% | −1,155 ppm | UNKNOWN | PASS / PASS | 144/144 | PASS |
| F4-B | 96 MHz | 542,674 | +0.4952% | +4,948 ppm | PASS | PASS / PASS | 144/144 | PASS |
| F4-C | 96 MHz | 537,026 | −0.5507% | −5,521 ppm | UNKNOWN | PASS / PASS | 134/144 | UNKNOWN |
| H7 | 128 MHz | 540,113 | +0.0209% | +198 ppm | PASS | PASS / PASS | 144/144 | PASS |

主机单调时钟各计 43,200,000 ms。每帧 40 tick，节拍标称 500 Hz，每帧 80 ms。偏差为 (净轮次 × 80 ms − 主机间隔) / 主机间隔。首末停核点和在线首末有效组的端点不同，分开核算。旧规则单边要求 539,988 轮，相对标称值只允许少约 22 ppm。该规则适合原始过程追溯，不能作为通用 HSI 准确度承诺。

### 时钟依据与条件

[实板配置与寄存器掩码](../../tests/hardware/clock_bench.py)和两个停核端点均核对了 PLL、RCC、SysTick、ELF 及预算计数器。F407 的 16 MHz HSI 经 ÷8、×192、÷4，TIM5 为 48 MHz。H743 的 64 MHz HSI 经 ÷16、×64、÷2，TIM5 为 64 MHz。固定倍分频在理想比例下保留输入的相对偏差。未把瞬时 PLL 抖动加成长期频率容差。

* 按 [ST DS8626 Rev 12 表 34](https://www.st.com/resource/en/datasheet/stm32f407ve.pdf#page=105)，F407 在 25 °C 的工厂校准参考为 ±1%，−10 至 85 °C 行为 ±4%。表注限定 3.3 V、PLL OFF，25 °C 项还限定未焊接器件。用较窄的 ±1% 作本次主机进展双边筛查，不用较宽范围放行。
* 按 [ST DS12110 Rev 11 表 37](https://www.st.com/resource/en/datasheet/stm32h743zi.pdf#page=128)，H743 在 3.3 V、结温 30 °C 的 HSI 参考为 63.7–64.3 MHz，相对 64 MHz 为 ±0.46875%。另有电压、温漂条目。H7 修订号的说明见 [ES0392](https://www.st.com/resource/en/errata_sheet/es0392-stm32h742xig-and-stm32h743xig-device-limitations-stmicroelectronics.pdf)。
* **观测偏差在上述规格参考容差范围内。** 本次为焊接板、PLL 开启，未同步测结温、电压或精密频率。故采用以上数值作为这组已知配置的工程比较带，未声称重现数据手册条件，也没有把全部偏差归因于振荡器。无需继续追查 HSI 误差。换用 HSE、其他电源或不同计时配置，必须重新选择参考。设定高精度时钟要求的产品应单独校准并给出环境范围。

### 调度与证据完整性

每站单独还原事件顺序，检查首尾读回、时钟选择、重启记录、各组的提交和摘要、相邻增量、计费、故障与预算重启计数、栈余量和漏期。只有首末和在线偏差均在选定范围内才通过轮次检查。时钟偏差不会抵消重启、计数回退、任务错误、漏期或缺组。最小栈涂色余量为 7,956 B，仅代表该负载。比较带之外的样本退回排查，不能单凭轮次数判定内核故障。

C 缺第 8、11、43、46、49、80、83、84、88、90 组，最大有效间隔 900,013 ms。缺口前后没有观察到启动变化，但不补点、不拼接。三板早期 1 kHz [自检](../SOAK.md)的 33 个观测组与 H743 [独立复测](../ENDURANCE.md)的 8 个组另行复算。旧 H7 第 10 到 11 小时间计数回退，分段保留，不用新长测抵消。

## 链路与调试

[ST RM0090，bxCAN 非自动重发与 CAN_TSR](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=1087)区分请求入邮箱、仲裁丢失、发送错误和发送成功。两端实际 NART 置位。每次提交只尝试一次，仲裁丢失不会自动重试。本次另逐位比较发送成功位图和对端收到的序号，结果完全一致。

| [独立短测](../../tests/alpha/results/mailboxes-live.json) | 入邮箱 | TXOK | ALST | TERR | 对端收到 |
|---|---:|---:|---:|---:|---:|
| A → B | 8,192 | 8,192 | 0 | 0 | 8,192 |
| B → A | 8,192 | 8,186 | 6 | 0 | 8,186 |

**短测通过。** 6 次为协议允许的仲裁结果，对应用而言这 6 次未交付。可靠投递需要应用确认、退避、重发和去重。刻意延迟接收时，32 次提交仅拿到 3 帧，与有限接收 FIFO 相容，不承诺无损。[原始拥塞和问答](../../tests/alpha/FIELD30.md)分开记录。长测 A 的 21、135 组和 B 的 73、101 组存在异常重复字及计数关系错误，连续 CAN 观测不足。短测 ALST 不能证明长测每个序号缺口的原因，未以端点累计量代替逐帧确认。

[ADC 板内和串口对照](../../tests/alpha/MONITOR.md)在第 549 轮给出完整 108 B，884 次板内比对一致，停核双副本与串口帧相符。另一组对照中 Flash 错 0/920，固定 SRAM 错 1,090/1,840。WFI 下三组静态对照分别错 1,300、1,278、1,373 个字，均替换成相同数值。NOP 对照错 0/2,208。**片内采样和独立数据核对通过，C09 在线 SWD 读数不可信，作为调试工具限制关闭 ADC 故障排查。** 不删 WFI。不得修补或重新采用已拒收样本。

[ST ES0182 Rev 19 §2.2.5](https://www.st.com/resource/en/errata_sheet/es0182-stm32f405407xx-and-stm32f415417xx-device-limitations-stmicroelectronics.pdf#page=10)涉及使能睡眠调试、预取关闭、Flash 等待周期大于零和指令四字节对齐等联合条件，描述唤醒后的指令行为。对照改动地址 0x08000616 及独立见证 idle 位置 0x080005F6 均非四字节对齐。这条勘误不能认定为本次 SRAM 读错的根因。

## 历史记录核查

[归档清单](../../tests/engineering/history.json)锁定原提交下六个结果目录共 385 份 JSON，按文件核对标识、失败、未知及错误字段。61 份记录关联下列复核组，含没有 FAIL 字段但有诊断或复验的样本。记录内的构建期硬件未测、负例预期拒绝、研究项和缺独立签审分开标记，不能当成设备异常计数。原结果中的旧 FAIL 均保留。未将每个寄存器非零值都解释为异常。

| 复核组 | 原始偏差与证据 | 当前处置 |
|---|---|---|
| fixture | [B5、B5diag、C0、C1、D9a/b、D11tr](../../tests/acceptance/checkpoints)及[复测经过](../history/R1-kernel.md) | 持锁超时与重试阶段耦合、后台状态和取样相位重叠、观测器误设每帧必有异常，均修订测试后复验。未接串口的空闲输入不是可靠参考，隔离电平后通过。[AN4899](https://www.st.com/resource/en/application_note/an4899-guidelines-for-gpio-hardware-settings-and-lowpower-consumption-on-stm32-mcus-stmicroelectronics.pdf)仅支持浮空输入有噪声的风险，未证明旧字节的物理来源 |
| fixture | [旧 F407 比例](../../tests/acceptance/validation/continuity.json)及[混合先导](../../tests/alpha/MONITOR.md) | 历史长测每轮 4 tick，新短测每轮 3 tick，按不同 ELF 的计数关系复验。16 MHz、500 Hz 时两个 M4 在 18 tick 墙钟内没有用完 13 tick 线程预算，余量和开销属于应用配置。250 Hz 与 PLL 配置分别记录，不能给旧配置补 PASS |
| dma | [D2a/b、原 ELF 断点、修复和复验](../DRIVER_TIMING.md) | H7 直接模式 FEIF 与 TCIF 同现，旧驱动误判。按 [RM0433 DMA](https://www.st.com/resource/en/reference_manual/dm00314099-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=642)区分直接模式标志，核对 NDTR、传输错误、路由和静止状态后复验。缓存交接见 [AN4839](https://www.st.com/resource/en/application_note/an4839-level-1-cache-on-stm32f7-series-and-stm32h7-series-microcontrollers-stmicroelectronics.pdf) 和 [片内实测](../../tests/acceptance/validation/h743-dma.json)。没有将 FEIF 一律忽略 |
| clock | [H7-TIM1-1](../../tests/acceptance/validation/clock-incidents.json) | 0x801 是 PLL 初始化时错误复查复位 HSI，曾导致 SysTick 未装载。平台修订 010c7eb、重建和实板复验后关闭。时钟容差不能解释零装载值 |
| debug | [F407、H743、G474 采集](../../tests/acceptance/validation/board-incidents.json)、[提交和暂停](../../tests/acceptance/validation/guard-incidents.json)、[各板工况](ENGINEERING.md) | 错用停核方式已更正。D15、D17、D19b 及后续无完整提交、异常重复字、暂停超时和身份不一致仍按次拒收。OpenOCD 的 3092511 提示不能单独确定停核失败原因。通过的同镜像复读仅覆盖对应时点 |
| history | [起停和中断前后记录](../../tests/alpha/results/soak-history.json)、[旧回退](../../tests/performance/results/soak-gaps.json)、[早期 H7 先导](../../tests/alpha/results/mixed-pilot.json) | 旧回退原因未知。先导第 642 轮进入 fatal，当时 TIM5 带冻结配置，停核期间计数不动不证明停核前已停表。保留独立异常，不能按供电或 HSI 销案。C 烧录中断另行完整安装复验，无拼接 |
| controller | [TIM 和片内 CAN 旧状态](DEVICE_RECOVERY.md) | 控制器重启残留曾可复现，取消、复位和新代读回复验后关闭 |
| storage | [TF 对照](../../tests/alpha/FOUR_BOARDS.md)、[修复实测](../../tests/alpha/FIELD30.md)、[撤销与联合通信](../../tests/alpha/LINKS.md) | F407 发送欠载、CMD17 接收溢出和 H7 多取 FIFO 已按 [RM0090 SDIO](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 与 [RM0433 SDMMC](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=2449)调整分步 PIO 后复验。B 的两张卡都在 A 可读，裸机也失败，属于板端例外，不能认定具体触点或 64 GB 容量。撤销测试标记寿命已修订。OLED 拆分命令并把单笔 6 tick 改成 18 tick 后联合复测 48 轮通过 |
| storage | [H7 旧 NOR 忙返回](../../tests/acceptance/validation/nor-incidents.json)、[扇区复核](../../tests/alpha/results/sector7.json)、[已知边界](../STORAGE.md) | 读路径已补等空闲和复验。180 tick 未收到回复但写入已生效，6 tick 擦除核对不完整。调整为 600 tick 与 9 tick 后各自通过。未确认写必须隔离，完整写入中断恢复仍缺实物证据 |
| tools | [旧编辑器](../../tests/acceptance/validation/editor-current.json)、[主机检查](../../tests/acceptance/validation/host.json)、[仿真](../../tests/acceptance/validation/simulation-incidents.json)、[工具与迁移](../STATUS.md) | 旧检查脚本、资源等待、格式、CLI、浏览器选择器、QEMU 主机超时及发布分包漏件均有对应修订和复验。历史失败保留，不能解释为 MCU 误差 |
| limits | [历史测量](ALPHA_TIMING.md)、[供应](ALPHA_SUPPLY.md)、[型号说明](../KNOWN_ISSUES.md) | G474 样片丝印已确认 RET6，[ST G474 料号表](https://www.st.com/resource/en/datasheet/stm32g474re.pdf)区分 xC 与 xE，实测不转给另一颗 RC。严格物理 WCET、完整机器码细化、工具资格及正式认证独立保留 |

## 仍需保留的证据缺口

* A22c 可选通用 SPI 与 I²C 组合访问缺指定实物对端。B13h 的 TF 和 NOR 完整在途写恢复、拔卡及双路同时写仍为 Experimental。已测单路和只读能力按原条件使用。
* C03 八项测量以已公开的起止点验收。额外要求完整异常进出、全部屏蔽路径或用户有效 CPU 下界时仍无完整证据。C12 的条件分析成立不等于任何实际工程均满足 4 ms 或一定有可用 CPU 余量。
* C06 的 C 站及 CAN 连续观测、旧 H7 回退与首轮停机继续单列。没有因此阻止常规开发。D08 的正式独立复核和完整 MC/DC 仍无结论，按扩展审核管理。

在含原提交的 Git 工作区运行 `python tests/engineering/field_review.py --negative`。它先核验归档输入，再将原始修订的测试和 SDK 放入临时目录执行旧版全量检查。无 Git 的分发包运行 `python tests/engineering/field_review.py --observations` 可检查 385 份摘要、已记录轮次、接收位图和 ADC 见证，不包含原固件源码的重放。两者均不接触开发板。
