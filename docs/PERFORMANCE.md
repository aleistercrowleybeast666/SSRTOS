# v0.1.0-alpha.1 性能与资源手册

[八项时序与调度分析](acceptance/ALPHA_TIMING.md) · [原始样本](../tests/alpha/results/pll.json) · [制品比较](../tests/alpha/results/pll-reuse.json) · [测量方法](../tests/alpha/README.md) · [历史 HSI 参照](acceptance/MEASUREMENTS.md)

## 当前移植分支的补充观测

[12 小时有线诊断](../tests/alpha/PORT_NIGHT.md)使用 500 Hz、80 ms 帧，F407 为 96 MHz，H743 为 128 MHz。F4-A、B、C 与 H7 分别推进 538,885、542,917、537,750 和 540,206 轮，监督任务漏期均为 0。前后停核读回和在线进度分开核算。另有 [80 MHz 的 G474RE 应用状态](../tests/alpha/G474_APPLICATION.md)，由无线侧取得 145 对，轮次净增 540,250。各值仅适用于对应制品和负载，不代表任务吞吐上限、无条件 CPU 供应或物理 WCET。

默认复制源码的工程与共享 SDK 布局可能有不同的 Flash 占用。`6e9e42a` 三份同名起步工程中，独立布局各多占 396 字节，RAM 不变。见[两种布局的构建对照](HANDOFF.md#复验结果)。建议按实际交付布局检查余量。

查占用可按目标查[起步配置](STM32_BINARIES.md)与[带授权设备镜像](STM32_REFERENCE.md#当前原生组基准)。[两板设备短测](../tests/alpha/PORT_DEVICES.md)使用另行构建的 HSI 镜像。下文的原性能分布保留原始版本和实验时钟。

## 先估算工程规模

下表为完整目标镜像。Flash 是装载段的实际编程字节，RAM 是已装载或预留的空间，包含应用、分区、静态栈与计量缓冲。不能由此推导内核独立尺寸、实际栈峰值或动态剩余内存。同一芯片也需按实际型号、分区、时钟、编译策略和服务选择重新构建。

下列台架配置以本轮目标构建为准，每格为 Flash / RAM 字节。`boot` 和 `compact` 使用不同测量或裁剪条件。Protected 使用 O0、禁 LTO。

**G474 的型号与配置**　表格沿用 G474RC 构建标识。2026-12-22 复核的实物是 STM32G474RET6。同一台架的实测值仅适用于该样片和对应配置，独立 RCT6 实板仍待验证。见[型号更正](KNOWN_ISSUES.md)。

| 工况 | 模式 | F407VE | G474RC | H743ZI |
|---|---|---:|---:|---:|
| `boot` | Standard | 5,728 / 5,544 | 5,808 / 5,544 | 6,028 / 5,544 |
| `core-hsi` | Standard | 9,936 / 8,712 | 10,016 / 8,712 | 10,320 / 8,712 |
| `compact` | Standard | 3,744 / 8,152 | 3,824 / 8,152 | 4,588 / 8,152 |
| `control_loop` | Standard | 19,617 / 28,696 | 19,697 / 28,696 | 20,037 / 28,696 |
| `services` | Standard | 32,993 / 43,488 | 33,073 / 43,488 | 33,689 / 43,488 |
| `service_load` | Standard | 76,173 / 87,080 | 76,253 / 87,080 | 76,701 / 87,080 |
| `multiboard` | Protected | 75,654 / 50,968 | 75,734 / 50,968 | 77,366 / 50,968 |
| `records` | Protected | 80,170 / 67,440 | 80,250 / 67,440 | 82,002 / 67,440 |
| `quota-pll` | Protected | 58,518 / 83,496 | 58,662 / 83,496 | 60,046 / 83,496 |
| `memory` | Protected | 70,402 / 116,704 | 70,482 / 67,552 | 71,994 / 116,704 |
| `dma_recovery` | Protected | 87,166 / 50,552 | 87,306 / 50,552 | 93,518 / 50,560 |
| `controller` | Protected | 84,054 / 50,464 | 91,510 / 50,464 | 94,558 / 50,464 |

[142 个配置](../tests/alpha/results/rebuild31.json)中，15 项变化已按[影响范围](../tests/alpha/REBUILD31.md)逐项[实板复验](../tests/alpha/results/retest31.json)。其余通过 ELF、BIN、HEX、工具、配置、规范化命令和原证据适用性比对。表内名称可用 `python tests/acceptance/engineering.py --find g474rc-quota-pll` 回查。

## PLL 下的 Standard 实测

SSC1 对每个打点区间、每个配置采集 32 次启动，每次 32 个样本。P99 和 P99.9 按最近秩计算。重复启动高度相关，样本尾部可能等于最大值。未建立概率保证、实际频率下界或物理 WCET。周期换算按配置频率，DWT 可能在睡眠和暂停时停计。

`switch` 只计内核选择区段。`budget_stop` 是切换路径的内部标记，`systick_phase` 是周期内相位。完整的 IRQ、不可抢占区、IPC、到期、窗口、恢复和 CPU 供应各自采用[独立的起止点](acceptance/ALPHA_TIMING.md)。不能把几张表的峰值相加作为最坏响应时间。

每格先列 CPU 周期，再列按标称主频换算的微秒。四份原有实测已与当前 SDK 重建的目标制品核对。

### STM32F407VET6 · 144 MHz

ELF `605f0d9225f4c0991c0c6f3a61dd1664214040cbbc303f9593a78e44359e0cc7`。1 组不同的启动观测。Flash 26,017 B，RAM 61,120 B。

| 区间 | 均值 | P99 | P99.9 | 最大观测值 |
|---|---:|---:|---:|---:|
| 上下文选择 `switch` | 3966.625 / 27.546007 | 10768 / 74.777778 | 10768 / 74.777778 | 10768 / 74.777778 |
| MPU 更新 `mpu` | 198.4375 / 1.378038 | 205 / 1.423611 | 205 / 1.423611 | 205 / 1.423611 |
| 通知唤醒 `wake` | 4049.5 / 28.121528 | 4066 / 28.236111 | 4066 / 28.236111 | 4066 / 28.236111 |
| 重启交接 `restart` | 11714.375 / 81.349826 | 11726 / 81.430556 | 11726 / 81.430556 | 11726 / 81.430556 |
| 预算耗尽后选出下一上下文 `budget_stop` | 4744.75 / 32.949653 | 5140 / 35.694444 | 5140 / 35.694444 | 5140 / 35.694444 |
| SysTick 周期内相位 `systick_phase` | 80 / 0.555556 | 80 / 0.555556 | 80 / 0.555556 | 80 / 0.555556 |
| 节拍处理 `tick_body` | 1774.75 / 12.324653 | 1786 / 12.402778 | 1786 / 12.402778 | 1786 / 12.402778 |
| 线程标识 `thread_id` | 70 / 0.486111 | 70 / 0.486111 | 70 / 0.486111 | 70 / 0.486111 |
| 通知发送 `notify_send` | 476.5 / 3.309028 | 628 / 4.361111 | 628 / 4.361111 | 628 / 4.361111 |
| 获取信号量 `semaphore_take` | 435 / 3.020833 | 435 / 3.020833 | 435 / 3.020833 | 435 / 3.020833 |
| 互斥锁 `mutex_lock` | 1563 / 10.854167 | 1563 / 10.854167 | 1563 / 10.854167 | 1563 / 10.854167 |
| 队列发送 `queue_send` | 841 / 5.840278 | 841 / 5.840278 | 841 / 5.840278 | 841 / 5.840278 |
| 单目标状态写入 `state_write` | 1962.03125 / 13.625217 | 1963 / 13.631944 | 1963 / 13.631944 | 1963 / 13.631944 |
| 多目标发布 `fanout_write` | 2632.34375 / 18.280165 | 2645 / 18.368056 | 2645 / 18.368056 | 2645 / 18.368056 |

### STM32G474RET6（STM32G474RCT6 配置） · 120 MHz

ELF `5ba9a5a4c6b8c37bb74da3f2735873f8db1e86add076baa9522c2aca41250a31`。1 组不同的启动观测。Flash 26,169 B，RAM 61,120 B。

| 区间 | 均值 | P99 | P99.9 | 最大观测值 |
|---|---:|---:|---:|---:|
| 上下文选择 `switch` | 2789.28125 / 23.24401 | 8146 / 67.883333 | 8146 / 67.883333 | 8146 / 67.883333 |
| MPU 更新 `mpu` | 167.5 / 1.395833 | 168 / 1.4 | 168 / 1.4 | 168 / 1.4 |
| 通知唤醒 `wake` | 2892.375 / 24.103125 | 2903 / 24.191667 | 2903 / 24.191667 | 2903 / 24.191667 |
| 重启交接 `restart` | 8918.3125 / 74.319271 | 8925 / 74.375 | 8925 / 74.375 | 8925 / 74.375 |
| 预算耗尽后选出下一上下文 `budget_stop` | 3136.78125 / 26.139844 | 3471 / 28.925 | 3471 / 28.925 | 3471 / 28.925 |
| SysTick 周期内相位 `systick_phase` | 71 / 0.591667 | 71 / 0.591667 | 71 / 0.591667 | 71 / 0.591667 |
| 节拍处理 `tick_body` | 1078.15625 / 8.984635 | 1088 / 9.066667 | 1088 / 9.066667 | 1088 / 9.066667 |
| 线程标识 `thread_id` | 61 / 0.508333 | 61 / 0.508333 | 61 / 0.508333 | 61 / 0.508333 |
| 通知发送 `notify_send` | 381 / 3.175 | 521 / 4.341667 | 521 / 4.341667 | 521 / 4.341667 |
| 获取信号量 `semaphore_take` | 291 / 2.425 | 291 / 2.425 | 291 / 2.425 | 291 / 2.425 |
| 互斥锁 `mutex_lock` | 982 / 8.183333 | 982 / 8.183333 | 982 / 8.183333 | 982 / 8.183333 |
| 队列发送 `queue_send` | 582 / 4.85 | 582 / 4.85 | 582 / 4.85 | 582 / 4.85 |
| 单目标状态写入 `state_write` | 1284.03125 / 10.70026 | 1285 / 10.708333 | 1285 / 10.708333 | 1285 / 10.708333 |
| 多目标发布 `fanout_write` | 1608.25 / 13.402083 | 1618 / 13.483333 | 1618 / 13.483333 | 1618 / 13.483333 |

### STM32H743ZIT6 · 160 MHz · I-cache 关，D-cache 关

ELF `0ddb351ac787885eda2aec1430f53273231b0685bc180d077018954b41afe83a`。1 组不同的启动观测。Flash 26,641 B，RAM 61,120 B。

| 区间 | 均值 | P99 | P99.9 | 最大观测值 |
|---|---:|---:|---:|---:|
| 上下文选择 `switch` | 4181.0625 / 26.131641 | 11540 / 72.125 | 11540 / 72.125 | 11540 / 72.125 |
| MPU 更新 `mpu` | 231.8125 / 1.448828 | 237 / 1.48125 | 237 / 1.48125 | 237 / 1.48125 |
| 通知唤醒 `wake` | 4327.6875 / 27.048047 | 4342 / 27.1375 | 4342 / 27.1375 | 4342 / 27.1375 |
| 重启交接 `restart` | 12633.8125 / 78.961328 | 12670 / 79.1875 | 12670 / 79.1875 | 12670 / 79.1875 |
| 预算耗尽后选出下一上下文 `budget_stop` | 4974.75 / 31.092188 | 5450 / 34.0625 | 5450 / 34.0625 | 5450 / 34.0625 |
| SysTick 周期内相位 `systick_phase` | 93 / 0.58125 | 93 / 0.58125 | 93 / 0.58125 | 93 / 0.58125 |
| 节拍处理 `tick_body` | 1785.625 / 11.160156 | 1794 / 11.2125 | 1794 / 11.2125 | 1794 / 11.2125 |
| 线程标识 `thread_id` | 91 / 0.56875 | 91 / 0.56875 | 91 / 0.56875 | 91 / 0.56875 |
| 通知发送 `notify_send` | 526 / 3.2875 | 721 / 4.50625 | 721 / 4.50625 | 721 / 4.50625 |
| 获取信号量 `semaphore_take` | 417 / 2.60625 | 417 / 2.60625 | 417 / 2.60625 | 417 / 2.60625 |
| 互斥锁 `mutex_lock` | 1829 / 11.43125 | 1829 / 11.43125 | 1829 / 11.43125 | 1829 / 11.43125 |
| 队列发送 `queue_send` | 957 / 5.98125 | 957 / 5.98125 | 957 / 5.98125 | 957 / 5.98125 |
| 单目标状态写入 `state_write` | 2019 / 12.61875 | 2019 / 12.61875 | 2019 / 12.61875 | 2019 / 12.61875 |
| 多目标发布 `fanout_write` | 2789.4375 / 17.433984 | 2803 / 17.51875 | 2803 / 17.51875 | 2803 / 17.51875 |

### STM32H743ZIT6 · 160 MHz · I-cache 开，D-cache 关

ELF `0843279907b52edb35245afca59439fe021ed9ddce66f0e0f4ba4a2649d296d9`。2 组不同的启动观测。Flash 26,713 B，RAM 61,120 B。

| 区间 | 均值 | P99 | P99.9 | 最大观测值 |
|---|---:|---:|---:|---:|
| 上下文选择 `switch` | 3123.125 / 19.519531 | 9134 / 57.0875 | 9134 / 57.0875 | 9134 / 57.0875 |
| MPU 更新 `mpu` | 172.376953 / 1.077356 | 189 / 1.18125 | 189 / 1.18125 | 189 / 1.18125 |
| 通知唤醒 `wake` | 3072.8125 / 19.205078 | 3086 / 19.2875 | 3086 / 19.2875 | 3086 / 19.2875 |
| 重启交接 `restart` | 9534.8125 / 59.592578 | 9860 / 61.625 | 9860 / 61.625 | 9860 / 61.625 |
| 预算耗尽后选出下一上下文 `budget_stop` | 3462.8125 / 21.642578 | 3854 / 24.0875 | 3854 / 24.0875 | 3854 / 24.0875 |
| SysTick 周期内相位 `systick_phase` | 63.9375 / 0.399609 | 75 / 0.46875 | 75 / 0.46875 | 75 / 0.46875 |
| 节拍处理 `tick_body` | 1112.125 / 6.950781 | 1168 / 7.3 | 1168 / 7.3 | 1168 / 7.3 |
| 线程标识 `thread_id` | 61 / 0.38125 | 61 / 0.38125 | 61 / 0.38125 | 61 / 0.38125 |
| 通知发送 `notify_send` | 340.75 / 2.129688 | 469 / 2.93125 | 469 / 2.93125 | 469 / 2.93125 |
| 获取信号量 `semaphore_take` | 258.6875 / 1.616797 | 267 / 1.66875 | 267 / 1.66875 | 267 / 1.66875 |
| 互斥锁 `mutex_lock` | 1230.4375 / 7.690234 | 1309 / 8.18125 | 1309 / 8.18125 | 1309 / 8.18125 |
| 队列发送 `queue_send` | 568.75 / 3.554688 | 615 / 3.84375 | 615 / 3.84375 | 615 / 3.84375 |
| 单目标状态写入 `state_write` | 1361.0625 / 8.506641 | 1471 / 9.19375 | 1471 / 9.19375 | 1471 / 9.19375 |
| 多目标发布 `fanout_write` | 1950.3125 / 12.189453 | 1961 / 12.25625 | 1961 / 12.25625 | 1961 / 12.25625 |

## 四板工程的资源开销

下表只选取与当前构建 ELF 相符的[实物短测](../tests/alpha/FIELD30.md)。各行都是包含观测代码的独立镜像。卡实验用单数据线 PIO。A 和 B 是不同的 F407 板。内存日志、双物理所有者和只读客户的任务集合不同。

| 站点与工程 | 模式 | MHz | Flash B | RAM B | ELF 前缀 |
|---|---|---:|---:|---:|---|
| A · CAN 请求 | Standard | 16 | 19,105 | 33,984 | `6462b7edaafd` |
| B · CAN 响应 | Standard | 16 | 14,121 | 25,400 | `7faa36c3eabd` |
| C · TF 和内存日志 | Protected | 16 | 101,706 | 68,344 | `8d0dfcf06937` |
| H7 · TF 只读 | Standard | 64 | 18,253 | 25,984 | `fa4214c991bf` |
| H7 · TF 写后恢复 | Protected | 64 | 107,450 | 68,344 | `636c36949dbd` |
| H7 · TF 和外部 NOR | Protected | 64 | 113,946 | 68,304 | `a50edd8616e8` |

在 H743 的双物理所有者短测中，卡服务应用停止 5 轮，NOR 仍完成 4 次读取。控制调用实测最大间隔为 500 tick，未见漏期。[十组供应分析](acceptance/ALPHA_SUPPLY.md)另列相位、抖动、阻塞、IRQ、调度开销和预算余量。观测和配置均不足以给出无条件供应保证。

## 按模板选起点

数据来自[安装后重建](../tests/alpha/results/templates33.json)。目标制品经过独立检查。仿真列的 PASS 指单独生成的 QEMU 自检镜像。SS512 为预期的实板专用拒绝。表内的 VG、VE 等不同料号不能互相代替。

| 示例 | 目标 | 模式 | Flash B | RAM B | 仿真 | 目标 ELF 前缀 |
|---|---|---|---:|---:|---|---|
| [benchmark](../examples/benchmark/system.toml) | STM32F407VGT6 | Standard | 25,505 | 61,120 | PASS | `6a6d0d67ad8e` |
| [blocks](../examples/blocks/system.toml) | STM32F407VET6 | Standard | 22,369 | 25,472 | PASS | `0a9c8fe8510d` |
| [bus](../examples/bus/system.toml) | STM32F407VGT6 | Standard | 9,476 | 10,520 | PASS | `d3c93a7a8458` |
| [c_app](../examples/c_app/system.toml) | STM32F407VGT6 | Standard | 6,648 | 6,584 | PASS | `e6dd4426ba33` |
| [components](../examples/components/system.toml) | STM32F407VGT6 | Standard | 8,648 | 7,192 | PASS | `60edaf7db679` |
| [comprehensive](../examples/comprehensive/system.toml) | STM32F407VGT6 | Standard | 35,961 | 78,304 | PASS | `43462d5ce206` |
| [control_loop](../examples/control_loop/system.toml) | STM32F407VET6 | Standard | 18,493 | 25,760 | PASS | `986075d33817` |
| [display_demo](../examples/display_demo/system.toml) | STM32F407VET6 | Standard | 14,573 | 25,400 | PASS | `8ded636589dc` |
| [driver](../examples/driver/system.toml) | STM32F407VGT6 | Standard | 13,549 | 25,400 | PASS | `dc1954bbe90b` |
| [dual_storage](../examples/dual_storage/system.toml) | STM32F407VET6 | Protected | 78,674 | 67,736 | PASS | `a2878e847ad4` |
| [dynamic](../examples/dynamic/system.toml) | STM32F407VGT6 | Standard | 12,472 | 8,344 | PASS | `5c810d8aaf43` |
| [events](../examples/events/system.toml) | STM32F407VET6 | Standard | 10,700 | 9,264 | PASS | `ccc900aac99c` |
| [f103](../examples/f103/system.toml) | STM32F103C8T6 | Standard | 2,252 | 2,704 | PASS | `aed30506833c` |
| [f103_adc](../examples/f103_adc/system.toml) | STM32F103C8T6 | Standard | 3,232 | 5,568 | SS512 | `2509fa086b8c` |
| [firmware_check](../examples/firmware_check/system.toml) | STM32F407VET6 | Standard | 72,261 | 49,952 | PASS | `11a963a7b466` |
| [frames](../examples/frames/system.toml) | STM32F407VET6 | Standard | 13,780 | 8,760 | PASS | `02ee790bc461` |
| [g474](../examples/g474/system.toml) | STM32G474RET6 | Standard | 2,476 | 5,264 | PASS | `7edc9171f1c7` |
| [h743](../examples/h743/system.toml) | STM32H743ZIT6 | Standard | 3,152 | 5,264 | PASS | `64b41d1c2a7e` |
| [incremental](../examples/incremental/system.toml) | STM32F407VGT6 | Protected | 66,770 | 66,984 | PASS | `ed27de5e3e34` |
| [ipc](../examples/ipc/system.toml) | STM32F407VGT6 | Standard | 9,756 | 7,664 | PASS | `dc70f711f224` |
| [minimal](../examples/minimal/system.toml) | STM32F407VGT6 | Standard | 2,484 | 2,704 | PASS | `5ac28f9831b6` |
| [minimal_led](../examples/minimal_led/system.toml) | STM32F407VGT6 | Standard | 3,308 | 5,288 | PASS | `c81004d52224` |
| [mixed](../examples/mixed/system.toml) | STM32F407VGT6 | Standard | 5,828 | 6,536 | PASS | `d471fb9b17f2` |
| [multiboard_demo](../examples/multiboard_demo/system.toml) | STM32F407VET6 | Protected | 75,654 | 50,968 | PASS | `f86627671bae` |
| [observer](../examples/observer/system.toml) | STM32F407VET6 | Standard | 17,641 | 38,872 | PASS | `6f0c5345c4e6` |
| [partition](../examples/partition/system.toml) | STM32F407VET6 | Standard | 15,753 | 62,584 | PASS | `c1381b78c1a1` |
| [protected_access](../examples/protected_access/system.toml) | STM32F407VGT6 | Protected | 66,898 | 67,120 | PASS | `8d5479ca332e` |
| [protected_device](../examples/protected_device/system.toml) | STM32F407VGT6 | Protected | 73,078 | 67,008 | PASS | `3113109e1c2e` |
| [protected_memory](../examples/protected_memory/system.toml) | STM32F407VGT6 | Protected | 69,902 | 116,704 | PASS | `c2af96a2ab06` |
| [protected_records](../examples/protected_records/system.toml) | STM32F407VET6 | Protected | 80,170 | 67,440 | PASS | `9fd5e8e41b5c` |
| [protected_recovery](../examples/protected_recovery/system.toml) | STM32F407VGT6 | Protected | 76,630 | 67,056 | PASS | `b6153cfa3f80` |
| [protected_timing](../examples/protected_timing/system.toml) | STM32F407VGT6 | Protected | 67,034 | 100,288 | PASS | `a02d3ed72ff5` |
| [realtime](../examples/realtime/system.toml) | STM32F407VET6 | Standard | 14,233 | 25,560 | PASS | `1a207c0376f6` |
| [rust_app](../examples/rust_app/system.toml) | STM32F407VGT6 | Standard | 5,984 | 6,536 | PASS | `f04b4b711f30` |
| [rust_console](../examples/rust_console/system.toml) | STM32F407VGT6 | Standard | 35,645 | 43,512 | PASS | `d50b5b0581dc` |
| [rust_dynamic](../examples/rust_dynamic/system.toml) | STM32F407VGT6 | Standard | 14,096 | 11,160 | PASS | `1e90ed174208` |
| [sd_fat](../examples/sd_fat/system.toml) | STM32H743ZIT6 | Standard | 55,405 | 50,736 | SS512 | `c484fa8ed9d1` |
| [sd_read](../examples/sd_read/system.toml) | STM32F407VET6 | Standard | 17,509 | 21,888 | SS512 | `3426bcaa17cc` |
| [services](../examples/services/system.toml) | STM32F407VET6 | Standard | 32,989 | 43,488 | PASS | `f5f03ca349bc` |
| [shell](../examples/shell/system.toml) | STM32F407VGT6 | Standard | 31,629 | 43,512 | PASS | `759e5e89a7f0` |
| [stepped_io](../examples/stepped_io/system.toml) | STM32F407VET6 | Standard | 20,900 | 11,424 | SS512 | `0a8f5754d447` |
| [storage_demo](../examples/storage_demo/system.toml) | STM32H743ZIT6 | Standard | 9,684 | 8,704 | SS512 | `a010eaa21d99` |
| [telemetry](../examples/telemetry/system.toml) | STM32F407VGT6 | Standard | 63,317 | 49,952 | PASS | `b5bc45c6dcf5` |

## 复算与迁移

在匹配版本的源码根目录运行 `python tests/alpha/performance.py`。本机站点的 `data/performance.csv` 提供同口径数值。自有工程先 `ss build <目录>`，再 `ss verify <目录>`，核对 `.ss/build/report.md`、时钟树、映射和实际装载段。栈、设备流量和任务执行成本按应用复核。要求确定性时须列出并验证最大阻塞、抢占延迟、总线干扰、时钟和截止期。
