# 用 Lean 核对已采集的计费区间

[保护矩阵](PROTECTION.md#p16) · [实测时序](TIMING.md) · [归档结果](../../tests/acceptance/validation/trace_certificates.json) · [定理](../../tests/acceptance/SSTrace.lean) · [生成与复核](../../tests/acceptance/trace_certificates.py)

三板共 12 组 SSBT1 轨迹，每组 512 段，合计 6144 段。每段分别投影到一个线程和一个应用。共有 1380 个非空线程周期、1191 个非空应用周期，逐个检查，含最后一个可能尚未完成的周期。

| 工况 | 来源 | 区间 | 线程周期 | 应用周期 | 计费总数 | 样本超额 | 核对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `f407ve-quota` | [D16](../../tests/acceptance/checkpoints/D16.json) | 512 | 61 | 46 | 3356695 | 2272 | PASS |
| `f407ve-lock_trace` | [D15](../../tests/acceptance/checkpoints/D15.json) | 512 | 117 | 71 | 5282029 | 0 | PASS |
| `f407ve-io_trace` | [D17](../../tests/acceptance/checkpoints/D17.json) | 512 | 73 | 73 | 9120517 | 0 | PASS |
| `f407ve-adc_trace` | [D17](../../tests/acceptance/checkpoints/D17.json) | 512 | 86 | 86 | 9952415 | 0 | PASS |
| `g474rc-quota` | [D16](../../tests/acceptance/checkpoints/D16.json) | 512 | 62 | 46 | 3397422 | 1729 | PASS |
| `g474rc-lock_trace` | [D15](../../tests/acceptance/checkpoints/D15.json) | 512 | 115 | 69 | 5496937 | 0 | PASS |
| `g474rc-io_trace` | [D17](../../tests/acceptance/checkpoints/D17.json) | 512 | 115 | 115 | 7963422 | 0 | PASS |
| `g474rc-adc_trace` | [D17](../../tests/acceptance/checkpoints/D17.json) | 512 | 79 | 79 | 9893846 | 0 | PASS |
| `h743zi-quota` | [D16](../../tests/acceptance/checkpoints/D16.json) | 512 | 47 | 35 | 10001043 | 7290 | PASS |
| `h743zi-lock_trace` | [D15](../../tests/acceptance/checkpoints/D15.json) | 512 | 137 | 83 | 16711760 | 0 | PASS |
| `h743zi-io_trace` | [D17](../../tests/acceptance/checkpoints/D17.json) | 512 | 341 | 341 | 52653987 | 0 | PASS |
| `h743zi-adc_trace` | [D17](../../tests/acceptance/checkpoints/D17.json) | 512 | 147 | 147 | 44725148 | 0 | PASS |

计费总数按线程汇总，与应用汇总相等。两者不能相加。单位为相应板卡的 TIM5 计数。0 表示该组有限观察未出现超过可用授权的结算。

## 结论如何得到

1. 先回放原有断言，核对版本、配置、完整 ELF、原始轨迹、窗口所有者、帧号和事件。选用输入完全一致的 12 份轨迹。原反例和失败继续保留。

2. Python 读取受测配置，将同一补充周期内属于同一账户的记录按原顺序分组。这里要求周期同步、每组从该周期的第一笔观察开始。最后未完成的周期只对已观察前缀下结论。独立复算两级开销总和、每次授权的最小值、按模计数和观测峰值。

3. Lean 对每个投影重新按 32 位计数差计算。检查每笔授权为正、未超过对应账户余额、到期位正确、余数一致，以及每次结算未超过授权和给定余量之和。使用原 [SSMeter](../../proof/SSMeter.lean) 的 `guarded`、`intervalBound`、`intervalCounts`、`intervalDebit` 与 `peakBound` 导出该组实际扣费、计数和剩余值。每组的总扣费不超过该周期预算加一次余量。

4. 运行 Lean 4.19.0，以 `decide +kernel` 对具体字面值求证，逐个检查 `#print axioms` 输出为 `propext` 和 `Quot.sound`。另有一次人为构造的跨圈正常轨迹和 15 个错误输入反例。本次归档只保存源摘要、输入、输出与数量，完整证明源可由原始记录再生成。

## 不可外推的部分

本次余量取对应样本中的最大超额。它是已记录序列的量，不是事先给出的硬件上界。quota 还须单独满足小于半个 tick 的实验门槛。其他三类的这些样本在余额耗尽前已经结算。条件定理适用于任意满足前提的输入，证明没有约束未来中断响应。

采集完整性、调试器、调用时刻、线程归属、输入分组、计数器没有整圈丢失和时钟连续性仍有外部假设。未证明无遗漏的机器码路径，也没有从核对中获得物理 WCET、供应下界或任意线程截止保证。

## 复现

```powershell
# 只重建证明输入，核对存档，未执行 Lean
python tests/acceptance/trace_certificates.py --check
# 实际重新编译模型并逐组运行 Lean，临时目录随进程结束释放
python tests/acceptance/trace_certificates.py
# 可选，输出到一个新的目录供逐项审查
python tests/acceptance/trace_certificates.py --work target/trace-review
```
