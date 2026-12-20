# 通信隔离和应用停止后的进度

本例是 `PROTECTED_DEV_UNVERIFIED` 测试固件，会产生一次预期的 UsageFault。参考芯片为 STM32F407VGT6，无外设和 GPIO 输出。F407VE、G474RC 和 H743ZI 由[台架脚本](../../tests/hardware/README.md)选择实际硬件描述与 128 KiB 布局。

```powershell
ss new DemoAccess protected_access
ss test DemoAccess --protected-dev
ss verify DemoAccess --protected-dev --simulation
ss build DemoAccess --protected-dev
ss verify DemoAccess --protected-dev
```

每帧 60 tick，每秒 500 tick。三个应用依次执行各自的 20 tick 窗口。端口号只在应用内有效，下面的位掩码按 `system.toml` 的连接顺序定义。

|应用|每帧的检查|
|---|---|
|publisher|向本地 0 号端口写入本轮序号，只有队列链路接收。向 1 号端口写入按位取反的序号，只有共享 State 链路接收。故障后的每一轮必须拒绝读取另一应用的故障记录。|
|candidate|从输出口读、跨应用读取、等待、回复、收集、写入及查询、停止、重启发布者九项操作均应拒绝。前四轮向自己的 0 号端口报告累计拒绝次数，只有监督者的审计队列接收。第五轮复查后执行预定的 `udf #0`。|
|supervisor|确认发布者始终处在第一代，取出唯一一份队列数据并连续读取两次状态值，核对代数和序列号。检查审计队列、异常类型、所属应用、窗口以及停止状态。|

仿真在第 25 轮结束，故障后已连续运行 20 轮。实板继续运行。报告只把有确认消息的前四轮共 36 次拒绝记入计数，另记录停止后的轮数。SWD 检查首尾提交号、发布相位及状态值，核对故障 PC 处的指令。归档的 JSON 不含可执行字节，离线读取只有 LOAD 范围证据。重排应用、端口或连接时要同步更新本例对编号和掩码的断言。

本例验证固定拓扑上实际执行的接口和恢复路径。它没有遍历所有端口组合、并发交错或总线等待时间，也没有给出物理执行时间上界。
