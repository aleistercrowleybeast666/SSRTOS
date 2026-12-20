# 双任务样例的指令路径上界

[采样和控制任务](../examples/realtime/control.c) 在 500 Hz 节拍下每 40 个节拍释放一次。下表统计从函数入口或上次完成调用的返回位置，到下一次提交完成或错误休眠请求的用户态路径。普通 Thumb 指令与 SVC 分开计数。包含错误分支，条件跳转按两个方向展开。每行的两项分别取上界，不假设同时达到。

| 芯片 | 任务 | 首次 | 后续每次 | 首次 / 后续路径数 |
|---|---|---:|---:|---:|
| STM32F407VET6 | `Sample_Run` | 32 + 2 SVC | 33 + 2 SVC | 5 / 6 |
| STM32F407VET6 | `Adjust_Run` | 54 + 3 SVC | 50 + 3 SVC | 7 / 8 |
| STM32G474RCT6 | `Sample_Run` | 32 + 2 SVC | 33 + 2 SVC | 5 / 6 |
| STM32G474RCT6 | `Adjust_Run` | 54 + 3 SVC | 50 + 3 SVC | 7 / 8 |
| STM32H743ZIT6 | `Sample_Run` | 32 + 2 SVC | 33 + 2 SVC | 5 / 6 |
| STM32H743ZIT6 | `Adjust_Run` | 54 + 3 SVC | 50 + 3 SVC | 7 / 8 |

## 能推出的时间结论

设每条普通指令的成本上界为 I 个 CPU 周期，每次 SVC 的成本上界为 S 个周期。I 必须覆盖最慢指令、流水线重填、多寄存器传送、存储器等待和屏障。S 必须包含调用进入、内核执行和所计的返回开销。若对每条路径，实际收费周期均不超过这两类开销之和，且满足下表右侧条件，则该段的收费周期不超过任务声明的 WCET 对应周期数。Lean 按每个入口单独证明这一蕴含。

| 芯片 | 任务 | 声明 WCET / tick | 充分条件，单位为周期 |
|---|---|---:|---:|
| STM32F407VET6 | `Sample_Run` | 3 | 33 I + 2 S ≤ 96,000 |
| STM32F407VET6 | `Adjust_Run` | 6 | 54 I + 3 S ≤ 192,000 |
| STM32G474RCT6 | `Sample_Run` | 3 | 33 I + 2 S ≤ 96,000 |
| STM32G474RCT6 | `Adjust_Run` | 6 | 54 I + 3 S ≤ 192,000 |
| STM32H743ZIT6 | `Sample_Run` | 3 | 33 I + 2 S ≤ 384,000 |
| STM32H743ZIT6 | `Adjust_Run` | 6 | 54 I + 3 S ≤ 768,000 |

3 和 6 tick 分别是标称时钟下的 6 ms 和 12 ms。它们是用户输入。I 与 S 尚无设备级证明。未计入的干扰、中断和被挂起时长需要另行分析。错误休眠请求不意味着工作成功，返回错误引起的重试循环也没有总时间上界。参见[停止延迟契约](REALTIME_TARGETS.md)和[单独负载的实测分布](PERFORMANCE_HARDWARE.md)。本表没有给出整套固件或板上端到端 WCET。

## 来自哪些指令

| 芯片 | 固件 ELF 摘要前缀 | 应用指令区摘要前缀 |
|---|---|---|
| STM32F407VET6 | `9331f75e1f219caf` | `6ed5b675733fe6f1` |
| STM32G474RCT6 | `1a8bcd3d83ea5b2c` | `61fc9d77e028a2d4` |
| STM32H743ZIT6 | `b0a74435a6dc2379` | `89a448c4d1f04039` |

采集器先运行 `ss-verify`，读取入口符号，复核应用 ELF、应用 BIN 与固件 ELF 的只读可执行加载段。每个目标保留应用原始字节、摘要、入口及分支统计，见[路径数据](../tests/performance/results/job-paths.json)。GNU objdump 提供独立的指令解码。Python 遍历直接跳转及返回栈，定位首次完成调用唯一的恢复点。后续从该点重走路径，检查仍返回相同的边界。

[SSJob](../proof/SSJob.lean) 直接读取应用段的小端半字，支持这个工程实际用到的 Thumb 指令子集和系统调用封装。成功的证明要求两个分支都有有限推导。未知指令、无匹配的返回、截断、超出探索深度以及死循环都会被拒绝。对每个目标和入口，Lean 内核检查具体字节和路径上限，并检查按声明周期计费的条件定理。汇编语义参考 [Armv7-M 架构手册](https://developer.arm.com/documentation/ddi0403/latest/) 和 [ST PM0214](https://www.st.com/resource/en/programming_manual/DM00046982-.pdf#page=142)。

信任边界包括 ELF 与符号提取、ABI 入口、初始及恢复寄存器、保存的返回地址、SVC 遵循约定、代码和栈不被破坏、指令不触发硬件异常，以及解码器对 Arm 指令语义的对应。模型不证明应用数据正确、编译器正确、外设时延或硬件安全。证据只对应列出的字节。改变工具链、优化级别或代码后应重新核对，不能把本表推广到任意工程。

## 复现

```powershell
. .\scripts\env.ps1
python tests/performance/job_report.py --check
```

`--check` 从归档的字节重新反汇编、生成 12 组入口命题、检查 46 条定理和传递公理，再比较报告。可加 `--rebuild target/boards` 比对三个已构建的 `*-realtime` 工程的应用字节，或加 `--records` 检查三份实板记录绑定的 ELF 摘要。`--capture target/boards` 用当前核验过的三个工程更新归档。脚本不连接探针。
