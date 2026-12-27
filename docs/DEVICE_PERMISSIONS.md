# 从板级接线到应用权限

`hardware.toml` 确定哪些设备可以由内核初始化。`system.toml` 中的 `apps.permissions` 限定各应用能做的操作。以下片段适用于 F407 的 TIM2，仅作接线示例。应用层的脉宽命令会改变真实输出，使用前应确认负载。

```toml
# hardware.toml
[pins]
PA0 = "TIM2_CH1"

[[devices]]
name = "TIM2"
pins = ["PA0"]
settings = { init = 1, period_us = 20000 }
```

```toml
# system.toml 的同一个 [[apps]] 内
permissions = [
    { device = "TIM2", rights = ["read"],  first = 0, last = 0, exclusive = true },
    { device = "TIM2", rights = ["write"], first = 1, last = 1, exclusive = true }
]
```

`first` 和 `last` 是闭区间端点，均默认为 0。端点的含义取决于设备。`read` 和 `write` 必须对声明的每个端点都成立。不同方向需要不同范围时分开声明。设备实例与实际引脚组合见[平台数据库](../platform/database)。

|设备|读写规则|端点|
|---|---|---|
|GPIOx|输入可读，推挽输出可读写|已声明的端口内引脚号，不能跨过未分配的引脚|
|USART1、USART2|读为接收，写为发送。rx_irq 需要独占读。异步发送还要同时有 `write` 和 `dma`，并配置 USART2 的 DMA 映射|0|
|SPI1|一次传输同时需要 `read` 和 `write`|0，已接线的片选|
|I2C1、I2C2|可分配读或写，[组合事务](STEPPED_IO.md)需要同条读写授权|0x08 到 0x77，七位地址，不左移|
|CAN1|发送需要写，接收需要读|11 位标准 ID|
|FDCAN1|发送需要写，接收需要读|发送限 11 位，接收必须等于唯一配置的 `rx_id`|
|TIM1、TIM2|读计数与写脉宽分开|0 读计数或管理，1 写已配置 CH1。见[内部比较](TIMER_CONTROL.md)|
|ADC1、ADC3|只读|实际选择的通道或单独配置的[内部参考](ANALOG.md)|
|DAC|只写|1|
|FLASH|仅平坦地址空间的完整 32 位字读取|需覆盖整字，起点按 4 字节对齐，末地址除以 4 余 3，范围限本工程声明的 Flash|
|QUADSPI|Standard 只读识别信息|0 为 JEDEC ID，1 到 64 为 SFDP 字|
|SDIO、SDMMC1 识别|Standard 每项须同时有读写权|一项一个命令编号，只允许 0、8、13、41、55|
|具名 SDIO、SDMMC1 或 QUADSPI|独占读，可另加写，实际写还需 `write_blocks=1`。禁止 DMA 和管理权限|SD 按 512 B 扇区，NOR 按 4 KiB 扇区 0–2047。只有[存储所有者](STORAGE.md)可访问|
|Standard 旧 SDIO、SDMMC1 扇区读取|启用 `read_blocks=1`，仅独占读|[扇区号闭区间](SD_READ.md)，每扇区 512 字节，无原始命令访问|

**共享和控制权**　同一设备要么全部共享，要么全部授权同一个独占应用。后者允许该应用分别列出多个端点范围。`configure`、`manage`、`reset` 为独占的控制器权限，端点为 0。它们不包含读写权，也不提供通用寄存器读写接口。`ss_driver_device_check` 是授权查询，实际操作仍受相应 DRIVER API 限制。不要通过两项授权组合一条需要多项权利的事务。

## 三层复核

1. 配置器要求设备存在且 `settings.init = 1`，校验选中的权限、方向、范围、复用与独占关系。`SS316` 定位到具体的应用和授权项。使用驱动包时先检查包的接口要求，`SS338` 表示板级能力不匹配，`SS339` 表示授权不能覆盖包的需求。
2. 打开 `build.lean` 后，`SS.cfgEndpoints*` 和 `SS.cfgGrants*` 检查生成的数字条件。独立镜像检查器重读最终 ELF 的 `GRANTS`，逐项比较应用、设备、权限位、始末端点和独占标志，并检查设备、引脚表以及实际启用的系统调用。
3. 事务经受控入口，用当前线程的应用身份查表。转移长度与端点的检查在实际操作之前完成。非特权 MPU 工程另有直接访问寄存器的故障测试。平坦地址空间不能阻止 C 代码直接访问 MMIO。数字定理未证明 MMIO 时序、驱动实现或外部器件的正确性。

在完整 Windows 包或已编译 `ss-cli`、`ss-verify` 的源码树根目录，用新的 PowerShell 终端执行。前两项使用临时工程，最后一项请指定一个尚不存在的目录。只看配置及驱动清单可省略两个 `--matrix` 以及最后三行。

```powershell
. ./scripts/env.ps1
$bin = if (Test-Path ./manifest.json) { './dist' } else { './target/debug' }
$env:SSRTOS_CLI = (Resolve-Path "$bin/ss.exe").Path
$env:SSRTOS_VERIFIER = (Resolve-Path "$bin/ss-verify.exe").Path
python tests/host/device_grants.py --matrix
python tests/host/packages.py --matrix
& $env:SSRTOS_CLI new D:\Projects\MemoryCheck protected_memory --embed-sdk
& $env:SSRTOS_CLI test D:\Projects\MemoryCheck
& $env:SSRTOS_CLI verify D:\Projects\MemoryCheck --simulation
```

授权测试选择一组有效的引脚组合，使用单线 SDIO 或 SDMMC1 以及独立的 H743 QUADSPI 信号。工具只检查配置、目标制品与模拟器结果，不会打开调试探针。设备权限应与应用故障恢复、调用超时和引脚安全状态一起设计。
