# 六应用温控演示

STM32F407 参考工程，Standard，启用 MPU、分区重建、端口权限与 Shell。传感器值来自程序生成的温度波形。控制值只送到内部通道。硬件描述仅选择 HSI 与 USART2 的 PA2、PA3，属于待核对的参考接线。当前验证使用 QEMU 的 F405 代理。

## 数据与权限

```mermaid
flowchart LR
    S["sensor · C"] -->|Queue| E["estimate · Rust"]
    E -->|State| C["control · C"]
    C -->|Queue| T["telemetry · C"]
    T -->|Buffer| M["console · C"]
    S -->|@samples · Queue| R["recorder · C"]
    S -->|@samples · State| M
    C -->|@commands · Queue| R
    C -->|@commands · State| M
```

每个应用只访问本分区的数据。三个 State 通道通过内核静态存储和受控快照复制实现单写者共享。Queue 的容量和溢出策略见 `system.toml`。监控与 Shell 同属 console，只有它获授串口权限。Shell 允许启停 sensor、recorder，禁止控制其他四个应用。串口为本地开发控制台，没有用户认证，不应接入不可信网络。

| 应用 | 行为 |
| --- | --- |
| sensor | 每 10 tick 发布 480～520 的模拟读数，单位为 0.1 ℃ |
| estimate | 核对输入范围、序号和代数，再进行四分之一权重的一阶滤波 |
| control | 目标默认 700，正误差乘 4，限制到 0～1000。数据超过 25 tick 或超出范围时置零 |
| recorder | 分开记录输入和指令，日志满后保留最近记录及覆盖次数 |
| telemetry | 将序号低字节、16 位小端指令和异或检查字节打包为固定四字节帧，仅供内部格式检查 |
| console | 校验通信帧、读取记录应用故障统计，另一线程处理 UART2 命令 |

`sensor.c` 和 `control.c` 用投递位图识别关键路径。更改连接顺序时需同步核对位图。停止发布者会清空直连数据。已被下游读取并重新发布的数据有各自的时效，不能只检查原发布者的状态。

## 在 SDK 根目录运行

```powershell
. .\scripts\env.ps1
ss build examples/comprehensive
ss verify examples/comprehensive
python tests/simulation/uart_loop.py
ss test examples/comprehensive
ss verify examples/comprehensive --simulation
python tests/host/control.py
```

普通固件的虚拟串口测试覆盖 40 条命令。可直接启动 QEMU 后逐条键入命令，退出时使用 Ctrl+A 再按 X。

```powershell
qemu-system-arm -M netduinoplus2 -nographic -serial null -serial mon:stdio -no-reboot -kernel examples/comprehensive/.ss/build/firmware.elf
```

```text
app list
sensor latest
control setpoint
control target 400
control output
control target 700
app stop sensor
control output
app start sensor
recorder count
log show recorder
telemetry count
watchdog status
fault list
```

执行控制命令后留出应用处理和数据过期时间。`control target 400` 会使控制量归零。恢复 700 且反馈有效时，输出回到 720～880。`app stop sensor` 后旧估计值逐步过期，输出再次归零。

`ss test` 单独编译故障注入版本。记录应用累计 16 条记录后触发一次 UsageFault。监督线程核对停机记录、最近日志和仍在工作的控制链，再停止采集、检查过期归零、重启采集并确认代数 2 与输出恢复。`tests/host/control.py` 在副本中关闭反馈过期检查时要求收到错误码 7，复原后再次验收。以上结果不能代替实际执行器的失效保护设计。
