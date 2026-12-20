# 双任务样例实板周期

同一份 [500 Hz 双任务程序](../examples/realtime/control.c) 分别在三块板上运行。每块记录 32 次采样任务和 32 次控制任务。每个线程从首次分派到完成服务主体结束为一个区间。期间可能包括调度、中断、其他线程和采样本身。对照 [SSJ1 计时范围](JOB_TRACE.md) 和 [Lean 指令路径](JOB_PATHS.md) 阅读。

| 芯片 | 线程 | 首次周期 | 后 31 次最大周期 | 全部最大周期 | 最大值按标称频率换算 / µs | 跨节拍 / 再次分派的样本数 |
|---|---|---:|---:|---:|---:|---:|
| STM32F407VET6 | `Sample_Run` | 1,124 | 1,119 | 1,124 | 70.250 | 0 / 0 |
| STM32F407VET6 | `Adjust_Run` | 1,545 | 1,536 | 1,545 | 96.563 | 0 / 0 |
| STM32G474RCT6 | `Sample_Run` | 1,254 | 1,255 | 1,255 | 78.438 | 0 / 0 |
| STM32G474RCT6 | `Adjust_Run` | 1,716 | 1,708 | 1,716 | 107.250 | 0 / 0 |
| STM32H743ZIT6 | `Sample_Run` | 1,608 | 1,374 | 1,608 | 25.125 | 0 / 0 |
| STM32H743ZIT6 | `Adjust_Run` | 1,947 | 1,884 | 1,947 | 30.422 | 0 / 0 |

每一行都是这个采集窗口内的实测值。没有测量时钟误差，也没有穷举缓存状态、异常相位或所有任务输入。不能把这些最大值用作已证明的 WCET。配置中的 3 和 6 tick 是声明值。系统停止延迟另见[时间契约](REALTIME_TARGETS.md)。

## 服务区间

各列独立取最大值，单位均为 DWT 周期。到完成服务开始的区间已包含先前的 SVC。服务主体只统计内核处理函数附近的代码，缺少异常进入和退出等开销。不能把各列相加或用其中一列替换调用成本上界。

| 芯片 | 线程 | 到完成服务开始 | 完成服务主体 | 一次任务所有服务主体累计 | 单次服务主体 |
|---|---|---:|---:|---:|---:|
| STM32F407VET6 | `Sample_Run` | 1,064 | 60 | 362 | 302 |
| STM32F407VET6 | `Adjust_Run` | 1,485 | 60 | 393 | 302 |
| STM32G474RCT6 | `Sample_Run` | 1,179 | 76 | 403 | 327 |
| STM32G474RCT6 | `Adjust_Run` | 1,640 | 76 | 441 | 327 |
| STM32H743ZIT6 | `Sample_Run` | 1,539 | 69 | 547 | 478 |
| STM32H743ZIT6 | `Adjust_Run` | 1,875 | 72 | 470 | 343 |

## 证据绑定

归档包含完整的 64 行小端记录、两次 ELF 校验对应的目标信息和采样内核的应用摘要。普通镜像和采样镜像的内核字节不同。两份镜像中的应用段摘要一致，均对应指令路径分析的应用字节。每个采样镜像额外预留 2,936 B 内核 RAM。Flash 列依次是有效节内容和 SWD 对照的 ELF 加载段文件字节。后者包含向量表后及正文前的段内对齐填充，F407 多 28 B，G474 和 H743 多 12 B。RAM 列为静态预留。

| 记录 | 标称 HSI | Flash / B | RAM / B | 应用摘要前缀 |
|---|---|---:|---:|---|
| [STM32F407VET6](../tests/hardware/results/f407ve-jobs-cycles.json) | 16 MHz | 14,997 / 15,025 | 28,480 | `6ed5b675733fe6f1` |
| [STM32G474RCT6](../tests/hardware/results/g474rc-jobs-cycles.json) | 16 MHz | 15,077 / 15,089 | 28,480 | `61fc9d77e028a2d4` |
| [STM32H743ZIT6](../tests/hardware/results/h743zi-jobs-cycles.json) | 64 MHz | 15,669 / 15,681 | 28,480 | `89a448c4d1f04039` |

```powershell
python tests/performance/job_report.py --check --records
python tests/performance/jobs_hardware.py --check
```
