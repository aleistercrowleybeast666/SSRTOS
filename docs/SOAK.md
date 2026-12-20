# 三板持续运行观察

每轮执行一次线程抢占、整数及浮点寄存器核对、队列收发、递归互斥、信号量、事件和通知检查。低优先级线程不主动让出。程序在出错时记录错误并停止提交成功轮次。测试使用周期节拍 1 kHz 的普通镜像，未配置输出引脚。

每组记录含两个不停核采样窗口，下表列出第二个窗口最后一次完整提交。时间从烧录记录的 UTC 算起，包含连接及读取开销。work 是按 32 位回绕的低优先级工作计数。

## STM32F407VET6

启动记录 2026-12-19T16:52:40Z，固件 ELF 摘要前缀 `a10913dc8243a4f4`。

| UTC 记录 | 已过秒数 | tick | 成功轮次 | work |
|---|---:|---:|---:|---:|
| [2026-12-19T16:52:44Z](../tests/hardware/results/f407ve-soak.json) | 4 | 4,466 | 1,116 | 1,972,467 |
| [2026-12-19T16:58:08Z](../tests/hardware/results/f407ve-soak-early.json) | 328 | 330,254 | 82,563 | 145,835,040 |
| [2026-12-19T17:07:59Z](../tests/hardware/results/f407ve-soak-quarter.json) | 919 | 924,426 | 231,106 | 408,211,514 |
| [2026-12-19T17:22:44Z](../tests/hardware/results/f407ve-soak-half.json) | 1,804 | 1,814,750 | 453,687 | 801,363,775 |
| [2026-12-19T17:52:56Z](../tests/hardware/results/f407ve-soak-hour1.json) | 3,616 | 3,636,310 | 909,077 | 1,605,734,330 |
| [2026-12-19T18:52:57Z](../tests/hardware/results/f407ve-soak-hour2.json) | 7,217 | 7,258,310 | 1,814,577 | 3,205,149,183 |
| [2026-12-19T19:53:04Z](../tests/hardware/results/f407ve-soak-hour3.json) | 10,824 | 10,885,994 | 2,721,498 | 512,106,696 |
| [2026-12-19T20:53:04Z](../tests/hardware/results/f407ve-soak-hour4.json) | 14,424 | 14,507,646 | 3,626,911 | 2,111,367,878 |
| [2026-12-20T03:31:28Z](../tests/hardware/results/f407ve-soak-hour10.json) | 38,328 | 38,545,982 | 9,636,495 | 4,136,361,838 |

## STM32G474RCT6

启动记录 2026-12-19T16:52:48Z，固件 ELF 摘要前缀 `b435fe26b46f856b`。

| UTC 记录 | 已过秒数 | tick | 成功轮次 | work |
|---|---:|---:|---:|---:|
| [2026-12-19T16:52:52Z](../tests/hardware/results/g474rc-soak.json) | 4 | 4,454 | 1,113 | 1,894,302 |
| [2026-12-19T16:58:13Z](../tests/hardware/results/g474rc-soak-early.json) | 325 | 325,462 | 81,365 | 138,402,786 |
| [2026-12-19T17:08:04Z](../tests/hardware/results/g474rc-soak-quarter.json) | 916 | 916,062 | 229,015 | 389,555,274 |
| [2026-12-19T17:22:49Z](../tests/hardware/results/g474rc-soak-half.json) | 1,801 | 1,801,206 | 450,301 | 765,962,596 |
| [2026-12-19T17:53:02Z](../tests/hardware/results/g474rc-soak-hour1.json) | 3,614 | 3,612,946 | 903,236 | 1,536,404,865 |
| [2026-12-19T18:53:03Z](../tests/hardware/results/g474rc-soak-hour2.json) | 7,215 | 7,212,358 | 1,803,089 | 3,067,054,657 |
| [2026-12-19T19:53:09Z](../tests/hardware/results/g474rc-soak-hour3.json) | 10,821 | 10,817,342 | 2,704,335 | 305,106,640 |
| [2026-12-19T20:53:09Z](../tests/hardware/results/g474rc-soak-hour4.json) | 14,421 | 14,416,366 | 3,604,091 | 1,835,591,436 |
| [2026-12-20T03:31:49Z](../tests/hardware/results/g474rc-soak-hour10.json) | 38,341 | 38,322,066 | 9,580,516 | 3,411,555,430 |

## STM32H743ZIT6

启动记录 2026-12-19T16:52:56Z，固件 ELF 摘要前缀 `bc9bd4c626b7ee68`。

| UTC 记录 | 已过秒数 | tick | 成功轮次 | work |
|---|---:|---:|---:|---:|
| [2026-12-19T16:53:01Z](../tests/hardware/results/h743zi-soak.json) | 5 | 4,433 | 1,477 | 4,263,578 |
| [2026-12-19T16:58:18Z](../tests/hardware/results/h743zi-soak-early.json) | 322 | 322,322 | 107,440 | 309,966,109 |
| [2026-12-19T17:08:09Z](../tests/hardware/results/h743zi-soak-quarter.json) | 913 | 913,556 | 304,518 | 878,535,435 |
| [2026-12-19T17:22:54Z](../tests/hardware/results/h743zi-soak-half.json) | 1,798 | 1,799,597 | 599,865 | 1,730,610,808 |
| [2026-12-19T17:53:07Z](../tests/hardware/results/h743zi-soak-hour1.json) | 3,611 | 3,613,256 | 1,204,418 | 3,474,745,494 |
| [2026-12-19T18:53:08Z](../tests/hardware/results/h743zi-soak-hour2.json) | 7,212 | 7,215,893 | 2,405,297 | 2,644,313,401 |
| [2026-12-19T19:53:13Z](../tests/hardware/results/h743zi-soak-hour3.json) | 10,817 | 10,823,225 | 3,607,741 | 1,818,396,321 |
| [2026-12-19T20:53:14Z](../tests/hardware/results/h743zi-soak-hour4.json) | 14,418 | 14,425,235 | 4,808,411 | 987,361,250 |
| [2026-12-20T03:31:39Z](../tests/hardware/results/h743zi-soak-hour10.json) | 38,323 | 38,340,392 | 12,780,130 | 2,510,933,361 |

## 复核方法与范围

运行 `python tests/performance/soak_report.py --check`。复核器逐次比较程序、芯片、采样方式、故障状态、计数差值及相邻和累计的 UTC 时间。该负载在本次 M4 和 M7 配置下分别每 4 和 3 tick 提交一次，首次等待 2 tick。要求这一观测关系在各快照成立。主机计时容差为 3% 加 2 秒，组内间隔容差为 0.5 秒。脚本还会在内存中修改七项条件，检查错误报告被拒绝。

这些采样能表明固件在各个观测点的状态与持续运行相符。两次读取之间的每一条指令没有被连续记录，不能排除所有瞬态异常，也不能据此推导失效率、精确时钟频率或 WCET。实际复测流程见[台架说明](../tests/hardware/README.md)。
