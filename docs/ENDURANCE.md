# STM32H743ZIT6 独立复测

首次三板测试出现过一次[计数回退](SOAK.md)，无法定位原因。复测从重新烧录起计时，不延长首次测试的任何一段。沿用相同的无引脚浮点抢占和 IPC 自检，每毫秒一个节拍。每次观测均用 SWD 在线比对已烧录的 ELF 段，不停核取两组样本。

烧录记录 2026-12-20T05:13:15Z，镜像摘要前缀 `89780eda686b39c3`。截至最后一次观测，经过 4 小时 0 分 15 秒，最后一次完整提交为 4,807,573 轮。各次计数符合连续进度检查。

| 观测记录 UTC | 烧录后秒数 | 节拍 | 完整轮次 | 低优先级工作计数 |
|---|---:|---:|---:|---:|
| [2026-12-20T05:13:21Z](../tests/hardware/results/h743zi-endurance.json) | 6 | 5,312 | 1,770 | 5,096,302 |
| [2026-12-20T05:14:33Z](../tests/hardware/results/h743zi-endurance-minute1.json) | 78 | 77,393 | 25,797 | 74,245,059 |
| [2026-12-20T05:18:23Z](../tests/hardware/results/h743zi-endurance-minute5.json) | 308 | 307,955 | 102,651 | 295,429,944 |
| [2026-12-20T05:28:23Z](../tests/hardware/results/h743zi-endurance-minute15.json) | 908 | 907,847 | 302,615 | 870,925,420 |
| [2026-12-20T05:43:24Z](../tests/hardware/results/h743zi-endurance-minute30.json) | 1,809 | 1,810,205 | 603,401 | 1,736,586,605 |
| [2026-12-20T06:13:25Z](../tests/hardware/results/h743zi-endurance-hour1.json) | 3,610 | 3,612,674 | 1,204,224 | 3,465,754,288 |
| [2026-12-20T07:13:42Z](../tests/hardware/results/h743zi-endurance-hour2.json) | 7,227 | 7,231,301 | 2,410,433 | 2,642,255,582 |
| [2026-12-20T09:13:30Z](../tests/hardware/results/h743zi-endurance-hour4.json) | 14,415 | 14,422,721 | 4,807,573 | 951,288,980 |

## 复核

`python tests/performance/endurance.py --check` 对每个时间点检查计数关系、时间间隔、镜像、目标和一致性标志。加上 `--hours 12` 可要求至少十二小时。复测不接受任何分段豁免。两次读取之间的所有指令没有被连续记录，观测不等同于证明不会复位、失效率为零或所有任务都满足时限。
