# 多板混合负载与连续性诊断

限已核对探针、MCU 和接线且无功率负载的独立台架。CPU 诊断不依赖外设。可选外部 CAN 只适用于本文列出的两块独立 F407，不能接入其他总线。旧的三板短测见下文。`--program-and-run` 会覆盖内部 Flash 测试区并复位目标，其他选项见下。

## 区分四板连续性和 CAN 结果

[四板复核程序](four_soak.py)保留原采集器的判据，按板比较追加日志与最终区间，校验镜像、配置、预算计数时钟、复位账本、负载、栈余量和每组进展。测量期间仅采样，不用 CPU 计数器反推没有缺测。每个 300 s 组读取 64 次，完整读数、拒绝次数和整组摘要分开保留。独立复现命令如下。

```powershell
python tests/alpha/four_soak.py --negative
python tests/alpha/four_soak.py --site F4-A --directory <完成的试验目录>/F4-A
```

第二条仅用于该板已结束的 43,200 s 实验。原判据要求监视器单调时钟满 43,200 s、144 组均有效、账本不变，且两次停核快照之间至少推进 539,988 轮。程序在原判据拒收时返回非零。单列首末可用在线样本的名义轮次耗时与主机经过时间的差，包含采样位置、主机与板时钟、调度以及调试干扰。不能将差值直接归因于振荡器误差或漏期。栈余量、恢复峰值和系统调用峰值为固件发布的自启动统计，含试验起点前的预热。计费增量仅为监督线程。每次故障含一次受控工作线程异常或预算耗尽，重启的是受监督应用。

### 试验开始前的历史记录

[九份原始记录](results/soak-history.json)由 `python tests/alpha/monitor_book.py` 离线还原。日志中的每个启动、停核、控制复位、失败、在线组和结束事件按原顺序保留。重新生成区间必须同时匹配日志和原区间的摘要。用已归档的两份 135 秒预试完成往返核对，另有八个拒绝测试。这些数据没有计入 12 小时。

| 阶段 | 原始结果及处理 |
|---|---|
| 首三轮，CAMPAIGN | H7 和 B 的 50 s 预试按原条件通过。A 一次启动阶段报错，另一次第 3 号采集组报错。旧协议没有每组独立的目标核对，不能套用新标准。 |
| 第四轮，CAN_PLL | A 的 115 s 预试第 1 号采集在 49.296 s 完成，已经超过该组截止时间。B 在控制复位阶段中断。两端不计通过。 |
| 正式长测前 | H7 首次启动阶段报错后另起实验。C 烧写中断，只在核对有效前缀、空白尾部和完整读回后继续。200 kHz 试读第一组 0/64，提前结束，随后重新核对原位固件、独立计时采集。 |

### CAN 统计范围

[双板计数复核](soak_can.py)先核对 CAN 两端各自的全程增量和累计值，另取双方第 2 个在线组中较晚的时间到最后一组中较早的时间。中段按各自实际时间截取，端点不插值，未同步的启动和结束仍在全程数据中。对每组首尾检查相同发布、计数关系和序号变化。有倒退时单列计数，不能逆推出丢失的帧数。每端 ID 不同，每个收到的有效序号都带应用层校验。驱动只把请求交给发送邮箱。周期试验中的提交不等于对端收到，成功解码的 CAN 样本也不能替代 CPU 采集。

[135 s 预试](results/soak-pilot.json)的 A、B 运行增量分别为 1,688 和 1,700 轮，监督恢复 844、850 次。中段两端各有约 60 s 的读数，A 提交 748、接收 754，B 提交 754、接收 748，序号缺口和倒退增量均为零。整段包含对端启动切换，A 有 49 个序号缺口、2 次倒退，B 有 48 个缺口。不能把中段结论外推到整段或后续长测。离线拒绝 45 项篡改，另用一个刻意缺测的副本检查结果保持 UNKNOWN。

## 采集对目标的影响

周期组不发出停核或复位请求。采集脚本只取运行记录、启动信息和芯片身份。但连接 OpenOCD 的目标配置时，`examine-end` 事件可设置调试寄存器。此版本的 F407 配置启用低功耗调试和停核时看门狗冻结，H743 还设置调试时钟等位。已归档[工具和配置摘要](results/adc-path.json)。不能把这种台架环境称为完全无扰、无寄存器写入的脱机运行，也不能据此估计功耗、看门狗反应或无调试器时的时限。边界处停核及可选的受控复位单独记录。

### C09 数据路径

运行 `python tests/alpha/adc_path.py` 离线交叉核对。下表每项都有 48 组 × 前后各 23 个固定参考字。表面完整指单看业务报文通过检查，没有使用独立参考。固定参考错读的组一律不能作为有效在线记录。

| 试验 | 固定参考错读 / 2,208 | 参考异常组 / 48 | 表面完整组 |
|---|---:|---:|---:|
| [初次 WFI](results/adc-witness.json) | 1,300 | 48 | 5 |
| [只换 NOP 的隔离对照](results/adc-idle.json) | 0 | 0 | 40 |
| [恢复 WFI](results/adc-idle.json) | 1,278 | 48 | 5 |
| [保留 WFI 的串口见证](results/field30.json) | 1,373 | 48 | 8 |

三次 WFI 实验错读的 **3,951 个字都等于同一值** `0x080001d1`。串口见证的 ELF 符号表中，`ss_kernel_thread_exit` 的地址带 Thumb 位后与它相等。[线程初始化](../../arch/arm/runtime.rs)会在初始寄存器帧中写入该入口。这个对应关系没有定位错误值的来源。不能用它填补或修复任何样本。

WFI 对照的两侧 DHCSR 都未报告睡眠的 7 组也错读了参考值。两侧状态不代表中间的完整时间段，不能只用这个条件筛选。位定义可查 [Arm CMSIS](https://github.com/ARM-software/CMSIS_5/blob/develop/CMSIS/Core/Include/core_cm4.h)。独立串口帧与固件自检见[台架结果](FIELD30.md)。保持正式 WFI，原始结果和 C09 UNKNOWN 均保留。

## 复现

先按[台架准备](../hardware/README.md)设置工具和 `SSRTOS_CLI`。每份工程必须使用新目录。隔离 SDK 的诊断钩子不会进入产品固件。新版采集器接受 F407VE 和 H743ZI 的任意子集及同型号多实例。G474 的历史轨迹仍可离线回放，本次不接入。

```powershell
$root = 'target/test-monitor'
foreach ($board in 'f407ve','h743zi') {
    python tests/alpha/diagnostic.py $board "$root/diag_$board" --build
    if ($LASTEXITCODE -ne 0) { throw "preflight $board" }
}
python tests/alpha/night.py --parent $root --select H7 F4-C --seconds 43200 --period 300
```

以上只构建和显示计划。把探针绑定放在仓库外的私有 JSON 中。键是实例名，每项含 `profile`（`f407ve` 或 `h743zi`）、`probe`（唯一探针序号字符串）和 `uid`（实读的三个 32 位无符号整数组成的数组）。可选 `khz` 仅允许 100、200 或 500。降速可能减少 WFI 期间的有效观测。拒绝重复探针、重复 UID、大小写冲突和未声明的实例。未指定 `--select` 会选择文件内全部实例，建议显式指定。

在确认可覆盖内部 Flash、供电稳定和主机禁止休眠后运行。每次使用全新输出目录。不得同时占用同一探针。下例用 `$privateTargets` 指向已核对的文件。

```powershell
python tests/alpha/night.py --parent $root --targets $privateTargets --select H7 F4-C --seconds 43200 --period 300 --output target/night-cpu --prove-reboot --program-and-run
python tests/alpha/night.py --replay target/night-cpu/H7/interval.json
python tests/alpha/night.py --replay target/night-cpu/F4-C/interval.json
```

外部 CAN 需要 F4-A 与 F4-B 相互连接，PB8 RX、PB9 TX，96 MHz PLL、PCLK1 24 MHz、500 kbit/s，标准数据帧 0x123 与 0x124。只在此隔离台架上使用以下命令。

```powershell
python tests/alpha/duplex_can.py $root F4-A
python tests/alpha/duplex_can.py $root F4-B
python tests/alpha/night.py --parent $root --targets $privateTargets --select F4-A F4-B --can-pair --seconds 43200 --period 300 --output target/night-can --prove-reboot --program-and-run
```

`--prove-reboot` 在计时前单独触发受控复位，核对前次提交、启动次数和原因。`--observe-installed <程序核对记录.json>` 只允许单个 CPU 诊断实例，不重新烧录、不追加复位。它仍需核对原程序和 UID 并停核取样。它会开启新计时，不能续接中断的试验。

脚本逐台核对工程、隔离 SDK、ELF 和工具、芯片、保护状态与实际装载段，内部 Flash 限前 128 KiB，不改选项字节。每块板单独计时，每次事件写入 `<实例>/events.jsonl`，最终记录为 `<实例>/interval.json`。一块板失败不取消其他观测。CPU 试验的通过不代表 CAN 无丢帧，通信计数应按双方共同在线的区间独立计算。保留各板启动、停核、对端暂时离线时的缺口。禁止拼接中断记录。结束时重装默认参考镜像需要重新执行[实板核查](../hardware/README.md)。

## 条件和判据

* O0、禁 LTO、启用 MPU 与 TIM5 预算、无 Cache。三板 96/80/128 MHz，TIM5 为其一半。系统节拍 500 Hz，帧 40 tick。工作应用与独立监督应用各 20 tick 窗口，各有 16 tick 应用预算与 13 tick 线程预算，独立的 8 KiB 用户栈。IRQ 与调度开销的配置值仍为声明。时钟由内部 HSI 和 PLL 配置，核对寄存器，未测量物理频率。
* 每帧先占用本地互斥量与唯一池块，确认二次申请耗尽。填满三个消息槽并验证第四条返回满。正常帧执行最小、4 或 11 tick 的有界工作，成功释放后再次释放必须拒绝。异常帧交替触发 UDF 或持续占用至超预算。监督应用验证对端代数、停止状态、故障种类及时间、消息清空与重新启动，下一帧确认初始化数据、池和互斥量可用。每帧再写 10 条日志，读回首尾，核对容量 8 的覆盖计数。该工作量模拟过载，不宣称所有时刻所有 CPU 均饱和。
* 同一板的起止各核对两份停核副本与已装固件。实时报告采用首尾提交字与 128 字节 FNV-1a 校验。拒收未提交、不一致或校验失败帧。12 h 计划每板每 300 s 采集 64 次，144 组。每组至少两个有效且有不同轮次的帧，保留有效数、拒收数、首尾、首个无效示例和所有原包摘要。拒收不补造，间隔缺组、超时、计数回退、代数不符、启动变化或停止进展均不能通过。复算相邻采样进展采用 1.5 s 加区间 5% 的偏差筛查，不能据此标定时钟。起止推进须达到至少 (目标秒数 − 1) × 500 tick。各实例按自己的单调时钟独立计时，历史三板短测使用共同计时。
* 每次有效报告应满足重启次数等于异常和预算停止之和、可见故障代数精确、无监督任务漏期、栈底涂色连续余量至少 512 B、动作在自身窗口内、恢复至首个被监督方读取的新脉冲小于 80 tick。栈检查只在两个明确调用点扫描涂色，不能给出未采样路径峰值。固定容量重复使用和代数检查覆盖被测路径，不能证明任意资源永不泄漏。
* `reset_stamp.S.in` 在启动初期保存 RCC 复位原因，设置 RMVF 清标志再读回。在扣除的顶部 16 KiB 中使用末尾 512 B，热复位保留上次提交和计数及反码，计数饱和，断电或签名无效时开启新代。冷启动不读取旧应用数据。未提交的历史只能用于诊断。Fault 记录含类别、应用、线程、代数、tick、PC、SP、状态、地址与 EXC_RETURN。断电后的跨代连续性和完整崩溃转储未保证。寄存器选择依据 ST 的 [F407](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/master/Include/stm32f407xx.h)、[G474](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-g4/master/Include/stm32g474xx.h) 与 [H743](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-h7/master/Include/stm32h743xx.h) 器件头文件。启动钩子只存在于隔离镜像。

## 历史三板短测

`python tests/alpha/mixed.py --negative` 复算下列结果及 153 个控制例。另用 `python tests/alpha/night.py --replay tests/alpha/results/mixed-pll.json` 检查主试验。时间单位来自各自配置。

| [共同 120 s](results/mixed-pll.json) | 起止轮次 | UDF / 预算停止 | 重启 | 日志覆盖增量 | 在线有效 / 拒收 | 未扰动栈底最少字节，工作 / 监督 |
|---|---|---|---:|---:|---|---|
| F407 | 32 → 1646 | 404 / 403 | 807 | 16140 | 46 / 338 | 8016 / 7956 |
| G474 | 32 → 1771 | 435 / 434 | 869 | 17390 | 48 / 336 | 8016 / 7956 |
| H743 | 31 → 1904 | 468 / 469 | 937 | 18730 | 350 / 34 | 8016 / 7956 |

三板在共同段前的受控热复位均记录为 2 → 3，保留副本逐字相同。期间无复位和错过监督期限的报告。恢复观测的最大值各 60 tick（120 ms），含等待后续调度窗口和消费者执行，未证明恢复时限。SWD 在线数据有大量无效帧，特别是两块 M4，应保留停核比对。样本没有独立同分布假设。校验摘要用于发现损坏，不构成身份认证。

* [第一轮 HSI](results/mixed-pilot.json)未通过。两块 16 MHz M4 在第 4 轮收到失败码 41。工作线程上限按墙钟 18 tick 设置，受处理开销影响，实际分派区间的累计计费不足以触发 13 tick 预算。额外[诊断镜像](results/mixed-m4.json)只在到达异常分支时记录两次系统调用。两块板 `thread_remaining` 均为 2，随后计数余数分别为 18,803 和 3,989，单位 32,000。部分计费须另扣，两次读取也不能当作原子快照。相同 16 MHz 下 250 Hz 对照，保持各项 tick 数但墙钟条件不同，F407 第 103 轮未提交拒收，319 轮看到 79 次预算停止；G474 93 轮看到 23 次。500 Hz 原条件仍失败，不能只用线程预算推算保证供应。
* H743 在首轮停核读取后卡在第 642 轮，连续六次未提交。现场 PC `0x0800dc70` 落在该镜像 `runtime::fatal`，SysTick 上下文，R0 `0x538`，CFSR 为 0。对应 Wall 时间核对失败，无法仅据此区分漏计、过早到达或计数跨度，也不能归因为供电。早期采集器会在未提交时也执行目标端镜像校验后恢复，现在仅在完整发布且即将重启时执行该校验，其他读取在主机逐段比较。**未证明**调试活动是唯一原因。不得把此记录解释为历史回退已解决。
* [QEMU](results/mixed-sim.json)独立代理 17 轮，自检验证 4 次 UDF 和 4 次 tick 预算恢复。最初错误要求仿真具备硬件计数接口并要求调试器统计软件耗尽，分别出现码 62 和预期异常数不符。硬件计量调用按编译能力选择，调试器只统计真实异常入口，软件耗尽仍由应用检查。该代理不能验证实物时钟、IRQ 或 DMA。

### 独立计时实验

`edges.py <板名> <隔离目录>/diag_<板名>` 只构建本板计时镜像。它覆盖诊断 SDK 副本的 `entry.S` 和 `quota.rs`，清零 128 B 记录头，只在 OS 已排除的顶部区记数。与 120 s 实验不同，计时插桩自身消耗时间。确认授权台架后，在相同命令末尾另加 `--probe <精确序号> --program-and-run` 才执行单板内部测试。已编程的同一制品如采集失败可用 `--capture`。切勿将这些副本装入 SDK。裸 SRAM 中未提交区域不进入[公开样本](results/edges.json)。离线执行 `python tests/alpha/edge_check.py --negative`。读出 TIMER IRQ 时刻、屏蔽类别和 512 个调度片段，并校验比较标志、时钟、入口和预算结算是否对应。该 IRQ 来源是芯片内部 TIM5 比较，不涉及板级引脚。未观测到的中断类型、边缘指令、预取和总线干扰未给定上界。

### C09 静态对照采集

[采集程序](adc_contrast.py)以当前 F407 VCP 固件为对象。线上测量分为请求 1 MHz 和 200 kHz 两组，每组交替使用 23 个字的一次读取和逐个读取。Flash 向量与 ELF 对照，SRAM 的固定常量与源码对照，另一个 SRAM 副本与串口第 549 轮的原始 23 个字对照。每组每种组合 10 次，保留全部数据。读取两端的 DHCSR 只能描述采样点。连接动作沿用调试器的配置脚本，不能宣称无扰动。线上测量之后单独停核复核 ELF、进展和故障信息并继续运行。未把停核数据加入线上统计。

[ST ES0182 第 2.2.5 节](https://www.st.com/resource/en/errata_sheet/es0182-stm32f405407xx-and-stm32f415417xx-device-errata-stmicroelectronics.pdf#page=10)描述特定调试、取指与对齐条件下的唤醒执行问题。当前 VCP 固件的 `ss_arch_idle` 为 0x080005F6，未满足该条的四字节对齐条件。不能据其解释在线错读。地址仅限此 ELF。未修改正式空闲指令。

`python tests/alpha/adc_contrast.py` 运行 65 项离线控制，`python tests/alpha/followup.py --root <16 个复建工程目录>` 只做制品预检。实际试验必须等同一台架的两端长测结束后单独启动。只读卡试验和 VCP 为两个独立动作，在线对照必须在同一个 VCP 镜像仍运行时执行。不得用一次或一段成功的对照覆盖其他读错记录。
