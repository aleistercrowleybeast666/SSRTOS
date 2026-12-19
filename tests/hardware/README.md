# 授权台架流程

runner.py 默认只打印计划，绝不自动发现或写入芯片。先目视确认型号、容量、电源、共地、BOOT、NRST、SWD、探针序号、板卡标识和 UART 连线。与用户确认目标和外设后才可加 --execute、--confirm MCU@board 和 --probe 序号。串口监控改用 --port COMn，支持 --seconds 和 --expect。debug 启动本地 OpenOCD 并复位暂停，GDB 客户端命令见预演输出。无安全选项或读保护操作。

```powershell
ss build tests/hardware/f407
python tests/hardware/runner.py flash tests/hardware/f407
python tests/hardware/runner.py debug tests/hardware/f407
python tests/hardware/runner.py monitor tests/hardware/f407
```

F407 工程只描述 HSI、PA2 TX、PA3 RX、115200 8N1 与 USART2_TX DMA，未确认时不可烧录。仅供 QEMU 的仿真镜像不可烧到硬件。验收顺序为只读识别与时钟、UART、线程抢占、FPU、IPC、MPU、时间预算、应用恢复、设备权限、隔离故障注入、周期测量与长稳运行。缺少回环和测量器件时保留未测项。F103 去掉 FPU，G474 增加 DMAMUX，H743 增加 Cache 和 RAM 域可达性。

`python tests/hardware/runner.py cycles examples/benchmark` 复核普通 ELF，输出暂停、读取和恢复计划，不默认连接探针。仅经确认的隔离台架可使用 `--execute --confirm MCU@board --probe 序列号`。这会临时暂停已经运行相同固件的 CPU，影响时钟、看门狗和外设时序。真实样本只在 Flash 各段逐字节一致且计数器有效时输出。参见 [DWT 周期采样](../../examples/benchmark/README.md)。
