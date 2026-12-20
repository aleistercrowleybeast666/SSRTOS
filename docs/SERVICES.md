# 系统服务验收

先运行 [无串口自检](../examples/services/README.md)，再用 [C 控制台](../examples/shell) 或 [Rust 控制台](../examples/rust_console) 输入命令。详细字段和错误码见 [公共 API](API.md)。所有测试报告只对应记录中的构建和硬件配置。

## 两块开发板上的服务联测

Standard，启用 MPU、两个应用、1 kHz 节拍、16 MHz 内部时钟。使用同一份 `console.c` 和 `sensor.c`，按板卡调整硬件描述与镜像空间。每块板执行 49 次 Shell 调用，包括有意失败的请求。直接从内存传入命令，未测接线或串口波特率。

|检查|触发方式|通过条件|
|---|---|---|
|线程、栈、时间和通信统计|`sys uptime`、`thread list`、`thread stack`、`thread budget`、`comm list`、`bus status`|读取实际线程和路由，切换、发布、读取计数持续增加|
|命令分发、参数、权限|`sensor scale 8`，再传 20、十六进制文本和超长整数|所有者执行，非法输入不改参数，跨域直接读写被拒绝，事件触发的新样本带比例 8|
|工作队列|4 槽填满，重复键、取消、延迟 10 tick、4 tick 周期、信号按位合并|返回 BUSY、FULL、EMPTY，信号合并为 5，积压合并为 4 次释放，查询不取走工作|
|日志|`log level 2` 后提交一条被过滤记录，再写 10 条|保留最新 8 条，覆盖 2 条，越界读取为空|
|追踪|`trace start`、等待切换、`trace stop`、再次等待|能读到切换事件，关闭后最新记录和覆盖数稳定|
|只读文件|列表、全文、分段、越界、非法路径|内容匹配，界外读不改变输出，未知文件返回 EMPTY|
|软件看门狗|暂停 90 tick，恢复后停喂 90 tick，超时时限 80 tick|暂停保持余量，运行时超时仅置传感器位，写入告警事件，迟到补喂返回 EXPIRED|
|监督与恢复|提交未收取的命令后重启，停止再启动|旧票据 STALE，告警清零，工作队列重建，比例回到 2，应用代次从 1 增至 3|

|板卡与原始记录|命令次数|控制台栈采样峰值|恢复后两次取样之间的发布 / 读取|节拍增量|
|---|---:|---:|---:|---:|
|[STM32F407VET6](../tests/hardware/results/f407ve-services.json)|49|1,516 B|808 / 202|4,040|
|[STM32G474RCT6](../tests/hardware/results/g474rc-services.json)|49|1,516 B|804 / 201|4,020|

两次 SWD 快照分别短暂停核并恢复，核对实际 Flash 与 ELF。传感器每 5 tick 发布最新值，控制台每 20 tick 读取一次，预期比例为 4 比 1。表中栈峰值为异常入口采样结果，不能直接用作缩栈后的安全上限。H743 同一示例已交叉编译并通过 M7 代理仿真，实板仍在独立持续运行观察中。

## 复查和交互

```powershell
. .\scripts\env.ps1
python tests/host/bench.py
python tests/performance/board_report.py --check
ss build examples/shell
python tests/simulation/uart_shell.py
ss build examples/rust_console
python tests/simulation/uart_shell.py --rust
python tests/host/service_matrix.py
```

前两条 Python 命令离线复查归档。QEMU 通过 USART2 后端向 C 和 Rust 控制台分别发送 51 和 54 条命令，覆盖新查询、边界输入和错误后的继续运行。最后一项单独启用工作队列、日志、软件看门狗、参数和控制台，检查其他服务未被意外链接。真实接线和交互式串口需单独测试。

### 手动观察示例

```text
work status sensor
log status sensor
sensor scale 8
sensor status
trace start
thread list
trace stop
trace status
watchdog status sensor
app restart sensor
sensor status
```

`sensor status` 在修改后应输出 `value=8`，重启后输出 `value=2`。未开启的功能从帮助和对应命令表中裁剪。控制台按授权读取服务统计，不能借快照直接读取其他域的私有数据。

## 遥测记录与文件重读

[遥测应用](../examples/telemetry/README.md) 在普通 MPU 分区内用 `smoltcp` 处理 IPv4/UDP 报文，用 `embedded-sdmmc` 操作 FAT16 内存盘。每批 40 条，每条 32 B。先核对损坏报文被拒收，再提交正确报文。每批占用八个 512 B 可写页，包含分区表、启动扇区、两份 FAT 首扇区、目录和三个数据页。写满 1,280 B 后检查追加限制，销毁卷管理器，再通过只读适配器挂载，逐条核对内容、文件末尾和越界行为。

|实板|两次读回间完成批数|完整记录 / 校验拒收|追加并逐条重读|每次重新挂载及核对读扇区数|
|---|---:|---:|---:|---:|
|[F407VE](../tests/hardware/results/f407ve-telemetry.json)|8|320 / 320|10,240 B|190|
|[G474RC](../tests/hardware/results/g474rc-telemetry.json)|9|360 / 360|11,520 B|190|

计数只包含完整批次。每批重新创建介质，累计流量大于单个文件配额。在两块板上分别观察到末批耗时 167、169 个节拍，均包括 40 次主动休眠。每批之后另休眠 500 tick。不同批数与 SWD 读回时机有关，不能用来给两种处理器排性能名次。

应用预留 RAM 从 64 KiB 降至 32 KiB，含 30 KiB 栈。两板该配置整套映像均预留 49,936 B RAM，已编程 Flash 分别为 62,553 和 62,633 B。只选择 `fat` 和 `udp` 的应用链接这些依赖，最小内核不包含它们。

## 固件候选包验收

[firmware_check 示例](../examples/firmware_check/README.md) 使用已配置的 `update` 库，运行在没有设备权限的应用域。128 B 缓冲接收 96 B 的 SSU1 演示包，校验通过后读取版本 4 和 16 B 的测试正文。检查了重叠和跳过、越界、取消后的缓冲范围、缺少最后一个字节、目标错误、旧版本、正文损坏，以及正常分块接收。

|实板|整组检查消耗的节拍|校验后继续运行|
|---|---:|---|
|[F407VE](../tests/hardware/results/f407ve-firmware_check.json)|375|3,250 tick 内 13 次心跳|
|[G474RC](../tests/hardware/results/g474rc-firmware_check.json)|385|3,000 tick 内 12 次心跳|

两板均为内部 16 MHz 和 1 kHz 节拍。表中时间包含全部正反例、复制和多次调用，不能当作单次验签耗时或上界。一次检查结束后仅更新心跳。整个过程只试验候选数据接收和验收，没有安装、启动新固件或改写启动配置。

## 与周期控制并行

[分区调度实测](SERVICE_LOAD.md) 把同一校验工作放在后台，前台为 250 Hz 的八点滑动平均，截止时间为一个节拍。F407、G474 分别记录 256 次周期释放，均未发现超期。报告将后台计算和后台休眠期间的调度延迟分开统计。

## 范围

[遥测示例](../examples/telemetry/README.md) 使用应用私有 FAT16 内存盘和 IPv4/UDP 内存回环。SD 卡、物理链路、USB 枚举和启动加载器各有独立的硬件条件。系统软件看门狗只生成并保留告警。处理策略由监督应用决定。
