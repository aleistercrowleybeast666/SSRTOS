# v0.1.0-alpha.1 试验复核

## 标准模式 PLL 与指令缓存

源基准为 [benchmark](../../examples/benchmark/README.md)，沿用 `SSC1`。用 `python tests/alpha/pll.py --negative` 从[原始值](results/pll.json)复算。每个配置 32 次短复位，每次成功完成 32 个样本才整组纳入。复位前逐段比对固件，核对复位 HSI 和关闭的 SysTick，再运行 350 ms 后暂停采集。逐次核对 PLL、分频、等待周期、电源档、VTOR、CFSR、缓存、完成字和样本头，末次核对所有 Flash 段。未测外部中断引脚或实际晶振。

| 平台 | HSI MHz | M / N / 输出分频 | CPU / AHB / APB1 / APB2 MHz | Flash 等待周期 | 指令缓存 / 数据缓存 |
|---|---:|---|---|---:|---|
| F407VE |16|16 / 288 / 2|144 / 144 / 36 / 72|7|无 M7 缓存|
| G474RC |16|4 / 60 / 2|120 / 120 / 30 / 60|4|无 M7 缓存|
| H743ZI |64|16 / 80 / 2|160 / 80 / 40 / 40|1|关 / 关，开 / 关各一组|

采用[平台限制](../../docs/STM32_PLATFORM.md)内的配置。起初给 F407 选过 N=144，配置检查按 SS221 拒绝，未烧录。实际使用 N=288。测量单位为周期，按标称 CPU MHz 换算 μs。均值取全部样本算术平均，分位数取排序后第 `ceil(p × n)` 项。每个指标 n=1024，P99 和 P99.9 分别为第 1014 和 1023 项。四组分别只有 1、1、1、2 种不同的完整采样块，固定启动序列会产生高度相关的数据。结果适合复查同一负载与对照缓存，不能解释为随机独立抽样、罕见事件的概率或 WCET。

### 复现

`python tests/alpha/pll.py --prepare f407ve --out <新工程>` 只生成源码。还可选 `g474rc`、`h743zi` 或 `h743zi-i`。在已确认的独立台架按[硬件流程](../hardware/README.md)构建、复核与烧录，限指定探针和已授权的内部 Flash 前 128 KiB。将 `ss flash --json` 输出中 `data.output` 的 JSON 对象保存为本机记录，含探针标识的文件不得上传。实际采集要求已运行匹配的镜像，操作会暂停、复位并恢复同一目标。

```text
python tests/alpha/pll.py --capture f407ve --project <工程> --probe <精确探针序号> --confirm-reset <完整ELF摘要> --flash-receipt <烧录记录> --out <新结果文件>
```

## 双实例存储

`python tests/alpha/storage.py` 在主机用 O0 和 O2 各检查 10,000 对请求、撤销竞态、拒绝、代数变化、过期、记录优先级、部分写入与隔离，并验证 23 个非法计划。`python tests/alpha/dual.py --out target/dual.json` 构建五个独立 Protected QEMU 工程并复核 ELF，记录在 [storage-ram.json](results/storage-ram.json)。每次复验写到新文件。

最初的异常和预算耗尽工程都返回 RESULT 1，前者有 1 个硬件异常，后者为 0。原测试向已停止应用发出 Restart，生命周期仅允许 Start。改为 Start 后两例均返回 RESULT 0。程序在 24 轮时要求日志完成 23 条、故障转存 1 条、客户端出现受影响的请求且随后恢复。软件预算事件不计入 QEMU 硬件异常数。移除样例要求恰好 3 次离线与 19 次完成。另两例各要求 22 次完成、23 条日志、0 故障。首次主机联合通道测试遗漏了两条记录之间的客户调度机会，现已显式检查这次空轮询；SPI 缺少写权限先由 SS316 拒绝。旧工程 `python tests/host/service_io.py --integration` 覆盖旧 Protected、Standard、平坦配置及关闭服务。所有这些结果都不代表物理 TF 卡或 NOR。
