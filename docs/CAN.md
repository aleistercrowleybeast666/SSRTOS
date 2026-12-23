# CAN 发送、确认与恢复

## 选择配置

[可编译的 C 示例](../examples/can_tickets)设置了硬件自动重发。[Rust 交叉构建用例](../tests/engineering/can_build.py)在 G474、H743 上选择了 64 字节 FD + BRS。[多路构建](../tests/engineering/can-multi.json)覆盖 F103 的 CAN1、F405 的 CAN2、F407 的 CAN1/2、G474 的 FDCAN1/2/3 和 H743 的 FDCAN1/2。F103 仅 Standard，其余系列按具体配置判断。CAN2 或 FDCAN3 可以单独启用，硬件编号与设备表顺序无关。

F103 及同时启用多路时请为每路指定 `tx_mode`。IOC 遇到 F103 的 CAN 别名时会转成 CAN1。多路导入如未指定重发策略默认采用单次。每路支持一个独占应用，一个应用可拥有多路。应用停止时仅撤销它拥有的端口。各端口分配独立的三个发送槽和互不重叠的票据，票据空间用尽后拒绝继续分配。若任一路配置有界软件重试，当前静态数组为每路预留三帧重试空间。未使用有界重试的镜像不预留重试帧。

原有 F4/G4/H7 单路工程仅设置 `init`、`external` 和原 FDCAN 的 `rx_id` 时，保留单次发送和旧接口。需要票据与超时的项目请显式写入 `tx_mode`。外部普通通信建议选择 1。Standard 和 Protected 使用同一个状态机。独占授权、周期 tick 及权限检查是启动这一接口的条件。新路径上旧的四字节发送及 FD 发送接口用脱离票据的有界提交，后续完成状态只通过新接口获得。

```toml
[[devices]]
name = "FDCAN1"
[devices.settings]
init = 1
external = 0
tx_mode = 2
retry_limit = 2
timeout_ticks = 20
bitrate = 500000
sample_point = 812
fd = 1
brs = 1
data_bitrate = 2000000
data_sample_point = 750
rx_id = 0x123
rx2_id = 0x80012345
rx2_fifo = 1
```

| 参数 | 语义 |
|---|---|
| `tx_mode` | 0 单次，1 硬件自动重发，2 软件有限重试。仅模式 2 接受 `retry_limit=1..15`，指初次提交后的额外次数。原始数据仅在模式 2 需要三份静态拷贝 |
| `timeout_ticks` | 1 到 2147483647。默认 100。请求超时 0 选配置值，非零不得超过配置。时间从第一次提交算起，重试不延期 |
| `external`、`tx_priority` | 0 回环，1 使用外部引脚。发送默认请求顺序，选择优先级 1 后由硬件按标识符排队。软件重试会重新入队，调用顺序不保证业务处理顺序 |
| `bitrate`、`sample_point`、`sjw` | 使用 bit/s、千分数和时间量子。自动求整数分频与段长并输出实际采样点。采样点允许偏差 50‰。也可显式指定 `prescaler`、`seg1`、`seg2` 三者，省略速率时由硬件时钟计算 |
| `fd`、`brs` | FDCAN 可选 FD，BRS 需要 FD。数据段使用 `data_` 前缀的同名时序参数。时延补偿由集成者按收发器配置 `tdc_offset` 与 `tdc_filter`，缺省关闭 |
| `rx_id`、`rx_mask`、`rx_fifo` | 缺省 0x123，精确匹配，FIFO 0。可选第二组 `rx2_` 默认 FIFO 1。掩码中 1 参与比较，两组不得重叠。不接收远程帧 |
| 授权 | 低 11 位为标准 ID。扩展 ID 必须使用最高位标记，另有 29 个有效位。读权限应覆盖每个硬件过滤区间，发送逐帧检查。只发送的所有者无权读取数据。复位另需端点 0 的 reset 权限 |

设置保存在 `hardware.toml`，授权保存在 `system.toml`。IOC 的 AutoRetransmission 和 NART 相反。导入保留原始参数，默认不使能设备。手工选择的分频必须匹配最终内核时钟。选择 BRS 前核实收发器和网络均支持目标速率，求解结果只覆盖片内时序。

## 操作和状态

1. 使用栈上的 `SsCanFrame`，有效长度为 0 至 8，FD 增加 12、16、20、24、32、48、64。保留字段为零，ESI 仅接收。调用 `ss_driver_can_submit_try`。成功时取得当前控制器内的票据，三个发送槽均被占用时返回 `SS_WOULD_BLOCK`。
2. 原线程用 `ss_driver_can_status` 读取。Pending、Retrying、Cancelling 为进行中。终态只可读取一次，读取释放槽位，旧票据返回 Stale。计数代表软件提交次数，无法从中推算硬件自动重发次数。票据耗尽后拒绝重用。
3. Sent 表示控制器报告成功。bxCAN 能区分 Arbitration lost 与 TX error。FDCAN 单次发送的 TXBCF 可能对应仲裁丢失或发送错误，返回 Disturbed。LEC 是控制器状态，不能归因到某张票据。硬件自动重发期间保留 Pending 直至完成或取消。
4. 显式 `ss_driver_can_cancel` 或到期会请求撤销。硬件完成位优先，撤销后仍成功的帧报告 Sent 并保留 abort_cause。已确认停止的请求按原因报告 Cancelled、Timeout 或 Bus off。若两个后续 tick 后仍无法确认停止，则请求控制器停机、标记 Isolated 并阻止重用。此界限是软件处置规则，无法证明故障硬件已物理停止。
5. `ss_driver_can_read_try` 只读取指定 FIFO，授权检查在释放 FIFO 元素前完成。另用 `ss_driver_can_diagnostics` 查看控制器状态、待发掩码、队列深度与错误计数。显式读取可能清除 FDCAN 的部分错误观测位。
6. 应用停止或重启时撤销全部请求，确认控制器静止并清理 RX。单线程退出时只撤销该线程请求。独占所有者可以调用 `ss_driver_can_recover` 重新初始化可撤销的控制器。已隔离的控制器须复位后再检查。应用协议应处理已发出的旧请求、迟到回复及去重。

## 依据及复验条件

bxCAN 参考 [RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)。FDCAN 分别参考 [RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)、[RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和 [M_CAN 3.3.1 §3.1.7](https://www.bosch-semiconductors.com/media/ip_modules/pdf_2/m_can/mcan_users_manual_v331.pdf)。H743 外部实验前核实 [器件勘误](https://www.st.com/resource/en/errata_sheet/dm00368411-stm32h742xig-and-stm32h743xig-device-limitations-stmicroelectronics.pdf) 中的 DAR 仲裁及发送 FIFO 条件。本实现不混用专用 TX 缓冲区与 TX FIFO。

主机测试使用寄存器模型及确定的事件序列。保留既有板卡记录。新路径尚需在匹配时钟和收发器下执行一次内部回环、双端仲裁、拔除对端、Bus-Off、取消竞态、恢复和跨代隔离核查。实板计时、线上顺序及控制器响应上界保持 UNKNOWN。

## IP 共享资源与板级复核依据

* F103 默认映射使用 PA11 RX、PA12 TX。单路 bxCAN 没有 CAN2 分割字段，共用的 USB / CAN 资源不能独立并发使用。参考 [RM0008](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf) 和 [器件数据手册](https://www.st.com/resource/en/datasheet/stm32f103r8.pdf)。
* F405 / F407 启动时为 CAN2 保留 CAN1 主时钟。CAN1 用共享滤波器 0 至 13，CAN2 用 14 至 27。当前每路使用所在分区的前两个或第一个滤波器，剩余项无效。FINIT 会影响接收，故系统初始化时一次配置，运行时单路恢复只读回本路关键字段。失配隔离，不能靠改公共滤波器修复。参考 [RM0090 的滤波器与寄存器说明](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=1117)。
* G474 每路有固定的 212 个 32 位字，按物理编号选取 848 字节区间。H743 的 10 KiB RAM 静态分成两份，第二个控制器的起始偏移是 1,280 字或 5,120 字节。H7 的筛选、FIFO 和 TX 起始地址寄存器以及 CPU 访问均使用相同的分区偏移。每路仅在自己的前 848 字节内布置当前队列。时钟由启动计划统一选择，恢复不复位整个 RCC 域。参考 [RM0440](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=1967) 和 [RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=2459)。
* 仿真寄存器测试见 [平台用例](../platform/stm32/src/can/tests.rs)，[驱动用例](../driver/src/can/tests.rs)验证票据、隔离和超时。复验时让两条独立总线并行，一路触发停止、重启及 Bus-Off，另一路保持序号收发。记录两路错误计数、已发、已收、缺帧以及旧票据处理，核对未恢复控制器的共享资源保持不变。尚无新增实板结论。
