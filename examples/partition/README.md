# 时间分区与过载观察

这个负载用来检查超期后谁还能运行。三个线程都只做计数工作，它们故意不调用 `ss_kernel_job_complete`。请在隔离台架或仿真环境使用。

```powershell
ss new D:/Projects/tick_lab partition
ss test D:/Projects/tick_lab
ss verify D:/Projects/tick_lab --simulation
ss report D:/Projects/tick_lab --simulation --json
```

SSStudio 和 VS Code 也可以选择“时间分区与逐节拍记录”，仿真后在“安全验证”中逐条查看。先选第 2 个节拍，再选第 3 个和第 8 个，比较线程限制、应用限制和周期补充。

每帧 8 个节拍。第一个应用占前半帧，应用预算 3 个节拍。High_Run 用完自己的 2 个节拍后，Low_Run 只能用剩下的 1 个。第 4 个节拍空闲。第二个应用的 Other_Run 使用后半帧。三个线程都故意错过截止期。128 帧共应记录 384 次超期、384 次耗尽事件、512 次切换和 384 个周期作业释放。预期 CPU 硬件异常数为 0。

仿真结果在 `.ss/simulation/schedule.bin` 和 `report.json`。完整轨迹、独立解码、主机测试及证明范围见[调度记录](../../docs/DISPATCH.md)。实际板卡不会在第 1024 个节拍退出，只有记录区停止写入。
