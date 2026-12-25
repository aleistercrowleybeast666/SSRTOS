# Protected 双存储入门

先使用片内 RAM，在 F407VE、G474RC 或 H743ZI 上运行同一套程序。无需接线，不访问外部设备。RAM 数据会在分区重新初始化时清空。

```powershell
ss new Twin dual_storage --mcu STM32F407VET6
ss test Twin
ss verify Twin --simulation
ss build Twin
ss verify Twin
```

`control` 每 60 tick 开始一次作业。它只做尝试式收发，即使 `card` 离线也会继续向 `audit` 交付日志。`samples` 交替写入和读回一个样本，`journal` 把系统日志和最近的可见故障分别记录到两个固定长度的环。故障数据来自内核预留区，记录动作由监督应用在普通线程中执行。`audit.count` 返回已完成的记录数。模拟自检在第 24 轮核对 22 次完成和 23 条日志。异常、预算耗尽与移除试验在仓库 `tests/alpha/dual.py` 中单独生成。

|参数|采样存储 samples|日志存储 journal|
|---|---|---|
|唯一应用与工作线程|card / Card_Run|audit / Audit_Run|
|应用与线程预算|14、11 tick|15、12 tick|
|独立静态缓冲|1024 B|1536 B|
|输入|2 个请求位，1 个回复位|2 个日志位，2 个故障位|
|超时|180 tick|240 tick|
|溢出|拒绝|日志丢最旧，故障拒绝|
|故障策略|停止并等待监督方处理|停止并等待监督方处理|

运行后查看 `Twin/.ss/build/services.json` 中的 `background.instances` 和各分区的 `ss_services.h`、`config.rs`。完整接口、事务限制和介质替换步骤见仓库 `docs/STORAGE.md`。
