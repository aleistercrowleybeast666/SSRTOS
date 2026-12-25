# 存储服务与多路记录

## 创建与划分

从 [dual_storage](../examples/dual_storage/README.md) 开始。`hardware.toml` 描述控制器、引脚、时钟与别名。`system.toml` 的每个 `[[services.storage_instances]]` 指向一个已声明的独立应用。一个物理控制器及其别名只交给一个所有者。若一个控制器连接多个介质，由这个应用按静态文件号或卷表复用控制器，不能分别交给不同分区。设备选择能力还取决于平台适配。旧的 `[services.storage]` 留作兼容，同一工程只能选一种声明。

每个所有者必须只有一个静态 SoftRt 线程，使用周期时钟、有界预算、MPU、权限检查和应用级恢复。每个工作线程在自己的时间窗内运行，不能调用无界阻塞接口，也不能跨分区持锁。非存储应用不得绕过所有者直接取得其控制器。`ss validate` 检查归属、别名、缓冲与端口，`ss build` 在最终链接时再检查栈、代码、数据段与实际 RAM 分区。内核不增加线程、全局锁或文件系统回调。各分区的服务状态、32 字节对齐的工作缓冲和队列相互独立。不同实例仍共享 CPU 与底层总线，集成方需为干扰预留时间。

## 调用和完成

* 每个客户有独立的一对 64 字节 v1 队列，满时拒绝。C 包含 `ss_services.h`，用 `SS_STORAGE_SAMPLES_CLIENT_INIT` 初始化 `SsStorageLink`，依次调用 `ss_service_storage_open`、`ss_service_storage_submit_try` 和 `ss_service_storage_collect_try`。Rust 在 `include!(env!("SS_APP_CONFIG"))` 后使用 `ss::storage::Client::open(STORAGE_SAMPLES_CLIENT)`、`submit_try`、`collect_try`。每次最多 32 B，一个队列对同一时刻只有一个请求。不得在关键线程等待回复。
* `WAIT` 或 `STALE` 时让出本次作业。`FULL` 表示提交没入队。`cancel_try` 只表示取消消息入队，等待 `CANCELLED` 才能确认。已完成的请求仍可能返回成功。超时仅表示调用方不再等待，可能已经写入。重复写入需要应用自己的幂等协议。票号耗尽拒绝复用，重新打开前须确认队列清空。重启后至少隔一 tick 才能提交。
* C 所有者使用 `ss_service_store_buffer` 和 `ss_service_store_advance_try`，Rust 用 `ss::storage::Backend` 和 `advance_try`。一次服务推进最多调用一次后端回调。内置 SD 后端的单次轮询回调可执行最多 8 次独立系统调用，介质状态改变就返回。每个系统调用之间可调度。所有者固定后端和上下文，回调只在本线程同步执行，禁止保存输入、输出或栈指针。`BEGIN` 发起，`POLL` 推进，未完成返回 `WAIT`。`ABORT` 只有在确认不会再访问设备缓冲时才能返回 `OK`。撤销不明必须隔离。服务端回复满只保留结果，不能再次操作介质。
* `OFFLINE`、`NO_SPACE`、`IO` 只可用于已静止的事务。无法判断时返回 `QUARANTINED`。应用内锁存只能保护本次应用生命周期，有物理在途事务的驱动还必须在特权端跨应用重启保持隔离。内存后端无物理在途事务。不得把一个 RAM 回调直接替换成阻塞式 HAL 循环。
* `Raw` 不链接文件系统。可选 `FatFs` / `LittleFs` 要求把 [适配器](../community/storage) 和经过审核的上游源码显式加入所有者。编译器检查选定的适配文件，具体介质函数、文件号、持久化语义和工作内存由集成方绑定。不能由文件名推断挂载成功、可预测延迟或抗掉电性。未配置实例时不编入新服务。

## 记录语义与恢复

`LogRecord`、`BinaryRecord`、`FaultRecord` 使用各自的 64 字节 v1 队列。发送端 `ss_service_diagnostics_submit_try` 使用独立计数器，接收侧 `ss_service_store_stats` 或 Rust `stats` 按文件号查询写入、过期、序号缺口、错误和部分完成计数。缺口不等于精确丢包数。每路独立设置队列容量、Reject 或 DropOldest、文件号和环形槽数。较小优先级数先选，相同优先级按配置顺序。持续高优先级流量可能使低优先级饥饿，应限制源速率。客户请求与记录交替获得发起机会，客户之间轮询。客户不能读写该实例保留的记录文件。

内核先把异常写入现有预分配故障环，线程按监督权读取 `ss_kernel_fault_read`，然后尝试将副本交给记录通道。内核不调用文件系统。示例仅导出最新可见的不同事件，故障风暴可能覆盖历史。每条记录分两次写入，只有两次均成功才计完成，第二次失败记部分完成。需要掉电原子性时应自行使用日志、校验和提交标志。默认环位置、计数器及 RAM 内容会随所有者重启重建。真实介质应先扫描有效记录或恢复检查点，再允许覆盖。

## B13h 适用条件和历史映射

原矩阵 P13 → B13h 记录了旧 SDK 在 Protected 中拒绝 SDIO、SDMMC1 和 QUADSPI 的行为，历史版本保持 N/A。Alpha 从引入具名所有者的版本起，B13h 改为授权、访问隔离、撤销、设备静止及恢复的组合要求。选择 Protected A29 或 A30 时自动带入 B13h。只用 RAM 实例无需声明物理介质。不得把旧拒绝记录复用为新支持证据。

|介质|硬件设置与范围|当前证据|
|---|---|---|
|F407 SDIO、H743 SDMMC1|`init=1, read_blocks=1`，默认单线 SDHC/SDXC，授权单位为包含两端的 512 B LBA|[实卡读、写后恢复与双介质](../tests/alpha/FIELD30.md)。按实测版本和 LBA 限定，读写均 Experimental|
|H7 SDMMC2|支持单独启用或与 SDMMC1 分别绑定工作线程，单线或四线、PIO 或 IDMA|[双卡接入](#h7-双卡)，实板 UNKNOWN|
|H743 QUADSPI|`init=1, nor_blocks=1`，W25Q64JV，授权单位为 4 KiB 扇区 0..2047|仅第 7 扇区。已测读撤销后恢复、单段写入、全部擦除校验及未确认擦除时的重启隔离。[成功与失败条件](../tests/alpha/README.md#b13h-写入擦除确认和重启隔离)分别保留。原生介质仍为 Experimental|
|SPI1、I²C1/2|既有受权分步总线，按设备接入适配器|具体存储芯片协议、短路恢复或页保证必须按适配器复核|
|FatFs、littlefs|所有者应用链接选定适配器与合法上游源，提供块接口|双实例 Protected RAM 工程均通过 QEMU。原生卡文件系统尚未实物验证|

在默认只读基础上，启用写入必须同时配置 `write_blocks=1`、一个可写客户或记录路由和独占的 `read + write` 范围。拒绝应用 DMA 权限、越界、仅写、管理权限、直接 SD 命令和旧 QSPI 识别入口。SVC 155 的受限接口见 [ss_media.h](../sdk/c/include/ss_media.h)。开始、轮询和取消分别指定操作及地址，原因不明的重试不能当作新的开始。仅编程开始或读取轮询需要当前线程栈上的数据块。每个设备一次一个事务，SD 单次最多 8 个 FIFO 字，NOR 一次最多 32 字节。驱动在 2 秒等值的 OS tick 后尝试中止，客户可使用更短请求期限。中止失败、写使能后状态不明或卡编程状态不明时，内核把设备保持在 Isolated，常规授权和重启均不能解锁。此时 PIO 不持有用户内存，独立应用可以继续。内部 DMA 使用下述独立窗口。

### 连续扇区与 H743 内部 DMA

在已有具名控制器上配置 `settings = { init=1, read_blocks=1, max_blocks=4 }`。共同启用写权限时才增加 `write_blocks=1`。H743 的 SDMMC1 与 SDMMC2 还可以加 `idma=1`，要求主 RAM 位于 AXI SRAM。保护域仍只授予指定扇区范围，禁止把应用指针直接交给硬件。默认值为一次 1 块、PIO。Standard 兼容只读入口不接受这些扩展。

- `ss_driver_card_try(device, code, first, count, data)` 和 Rust `Device::card_try(action, first, count, data)` 只供所有者线程使用。1 到 4 个连续逻辑块必须在同一项授权内，起点、长度、读写方向、设备和线程在整个事务中保持一致。多块使用 CMD18/CMD25，数据计数、CRC、活动标志检查后发 CMD12，再用 CMD13 确认卡就绪并处于传输态。确认之前不会交付读取结果。
- 编程开始和读取轮询各需要当前栈上 `512 × count` 字节。其余阶段传空指针。内核保留相应静态容量，接收成功或提交写入的系统调用会一次复制该前缀。若限制最大不可抢占时间，先用小的 `max_blocks`，将拷贝、缓存维护、命令和窗口间隙纳入测量。高层 `ss_service_media_step` 仍按单块执行局部更新和读回校验。
- 开启 IDMA 后再预留 `512 × max_blocks` 字节、32 B 对齐的专用窗口。固件核对设备表，验证器检查窗口大小、地址、与其他 DMA 分配是否重叠。缓存交接只操作完整专用行。应用始终不能借用该窗口。开始和完成各检查一次使能状态，收到 DATAEND 后确认传输计数归零、引擎停止，回收接收缓存，再分批搬回。中止时若 DMA 仍在途、多块卡未确认停止或写入状态不明，控制器及其窗口隔离至硬件复位。复位前先评估介质一致性。
- 默认单线，F407 具名数据时钟 50 kHz，H743 为 200 kHz。只按数据位计算，4 扇区分别需要 327.68 ms、81.92 ms，另有协议开销和设备等待时间。项目必须选择能持续服务 FIFO 的调度方案。读写接口不提供掉电原子性、文件系统一致性或物理时间保证。
- 主机复验覆盖整段授权、部分传输、CMD12 错误、卡忙、读取和编程、IDMA 停止失败及缓存顺序。见[模型测试](../platform/stm32/src/sd/tests/ranges.rs)与[固件制品](../tests/engineering/card-build.json)。新组合为 Experimental，待使用独立空白分区复核多块内容、拔卡、异常、预算中断与恢复。旧单块记录只适用于原版本。

### 访问范围和时间预算

* 客户只持文件或记录路由的权限，不直接持控制器。授权范围先换算成物理块，写入还要覆盖预读与校验。只有存储所有者的线程可提交介质事务。具名卡服务与 Standard 直接读接口的寄存器配置见[读卡说明](SD_READ.md)。
* 轮询有上限仍需足够的工作窗口。每次 SD 系统调用最多移动 8 个 FIFO 字。一次 SD 后端轮询回调在没有发生上层介质状态改变时最多发出 8 个此类调用。回复满时只重试投递。客户取消不会回滚已经发送的写命令。
* H743 [双实例试验](../tests/alpha/FIELD30.md)的 1 ms tick、500 tick 帧分配为控制 20、卡 400、NOR 80，线程预算分别为 12、370、64。该配置实测 36 轮、控制调用最大间隔 500 tick。更换频率、卡、文件系统、服务窗口或优先级后需按[条件分析](acceptance/ALPHA_SUPPLY.md)重算并复测，不能把该间隔当作调度保证。

### 设置写入时限

客户的超时从提交开始，**恰好到期也会超时**。要留出排队、等待工作线程窗口、预读、编程、写后校验、回复和客户读取的时间。每个介质步骤都可能跨到下个作业。若同一客户从下一周期起、固定同一相位、每周期只取一次回复，周期为 `P`，时限为 `T`，则最多有 `floor((T - 1) / P)` 个轮询机会。实际就绪、抢占和抖动会改变结果。SSStudio 对单线程周期客户显示这个提示，不替用户决定时限。

[H743 实验](../tests/alpha/results/sector7.json)使用 60 tick 帧和 500 Hz 时钟。把 RAM 模板的 180 tick 直接用于板载 NOR 写入，客户未得到成功确认，但介质标记已存在。改用独立的 600 tick 配置，观察到写入工作线程用 48 步、跨 186 tick 完成。正常擦除的 6 tick 工作片未完成整区复核，9 tick 工作片在合计 726 tick 后成功。这里的间隔包含等待运行窗口的时间，不是连续 CPU 占用或上界。更换介质、时钟、帧和负载后应重新测量。

收到超时或隔离结果，先停止相关写入，保留票号与目标位置。由集成方确认设备静止及记录内容，再决定是否恢复。不要因为客户未收到成功回复就在同一位置重写。需要掉电恢复的应用还需在介质上实现自己的提交和去重协议。

### 真实介质示例

只在已经明确分配了一个裸卡扇区和两个连续空 NOR 扇区时，用 `python scripts/dual_media.py TwinIO --card-sector <LBA> --first-nor-sector <扇区>` 生成 H743 双实例写入工程。工具不会连接探针。实际执行会改变介质。必须在接线、供电、空白区域、卡容量和 MPU 确认后才可试用，不能指向文件系统、分区表或未知扇区。示例不自动擦除。

* 生成的 H743 物理工程使用 1 kHz tick，500 ms 一帧。控制、卡、日志各分配 20 / 400 / 80 tick，应用预算 15 / 380 / 70，线程预算 12 / 370 / 64。卡和 NOR 的循环每次最多 16384 步，时间检查分别为 330 和 46 tick。时间检查在开始下一步之前执行，不能保证当前一步正好在检查点结束。
* [双只读实测](../tests/alpha/FIELD30.md)验证了同一调度配置的隔离与进展。单独进行的卡写入恢复、NOR 读写试验和[新版写入示例的构建检查](../tests/alpha/results/media32.json)不能替代双介质同时写的实板结果。示例保持 Experimental。
* TF 样例每次启动只发起一次样本写入，收到确认后单独读一次。超时、离线、满队列、读回不一致等终止性错误发生后不再提交，监控与日志循环照常运行。**复位会重新开始一次实验**，务必先核对上次结果。
* 两个 NOR 文件各有 64 个 64 B 槽。独占工作线程写第一半之前，分步检查两半均为全 FF。槽已有内容、不完整、达到容量或写入报错时，该文件不再编程。驱动仍能确认空闲时，另一文件可继续使用。无法撤销时整个实例隔离。重启后从首槽核查，不会搜索下一个空位。需要续写时请另行实现可恢复的提交协议。
* 以上仅是[物理示例的附加策略](../tests/alpha/README.md#双物理介质示例的有限写入)。RAM 示例继续使用原循环策略，适用于可覆盖的内存。硬件控制器、上电复位和掉电期间的持久性另行验收。

原生服务支持 1..32 B 单块内请求，跨块请求必须由集成方拆分。先读入私有块，局部修改，编程后再核对整块。NOR 软件显式擦除才使用独立的 4 KiB 命令。对时间敏感的集成方须检查窗口边界下 FIFO 服务间隔与超时。配置验证不能证明物理卡的持续吞吐、断电持久性或重插身份一致性。

驱动状态机按 [ST F4 卡接口](https://github.com/STMicroelectronics/stm32f4xx-hal-driver/blob/master/Src/stm32f4xx_hal_sd.c)、[ST H7 卡接口](https://github.com/STMicroelectronics/stm32h7xx-hal-driver/blob/master/Src/stm32h7xx_hal_sd.c)、[RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和 [W25Q64JV Rev C](https://media.digikey.com/pdf/Data%20Sheets/Winbond%20PDFs/W25Q64JV_Rev_C.pdf) 核对。只复用了本仓库的驱动实现。证据入口为 [Alpha 台架记录](../tests/alpha/README.md)。

## 用 SSStudio 配置

1. 从“新建工程”选择 `dual_storage`。打开“应用与线程”，为每个实例准备独立的静态单线程应用和足够的栈与 RAM。在“时间调度”分配窗口、优先级与截止期。使用英文时对应页面为 Applications 和 Timing。
2. 打开“系统服务 → 异步存储”（Services → Asynchronous storage）。选定空闲应用，添加存储实例，设置工作线程为 `SoftRt`、应用与线程预算、恢复策略、介质、静态缓冲和时限。选择 FatFs 或 littlefs 后，需将上游和适配器源文件加入对应应用。请先检查其许可证。
3. “添加客户”会增加一对专用队列，默认只读。“添加路由”创建独立记录队列。可为各路设置文件编号、槽数、容量、优先级和溢出策略。调整请求时限会同步相应的独占队列。移除时会确认是否删除对应的专用端口和队列。既有权限与源文件需单独检查。
4. 使用 Device 时，先在硬件中选择已接线的控制器和引脚，再在异步存储中绑定。SDIO、SDMMC1、SDMMC2 或 QUADSPI 要启用分步读取。需要写入时必须单独启用写入开关，并在“资源权限”分配允许的读写范围。**不要在有文件系统或用户数据的介质上调试裸块写入。**
5. 保存两份配置后，核对生成的端口和客户端常量，同步调整工作线程中的文件表、容量和记录处理。编辑器不会改写已有的应用逻辑。最后构建、独立校验，再按实物条件决定是否烧录。`dual_storage` 默认只访问 RAM。

## 从本地 FatFs 新建 SD 卡工程

准备本地 STM32CubeH7 1.12.1 的 `Middlewares/Third_Party/FatFs/src` 目录。生成器核对 `ff.c`、`ff.h`、`diskio.h` 三个文件的 SHA-256，完整保留上游文件及其声明。发行包不附带这三个文件。导入后，`fatfs-origin.json` 记录来源、摘要及初始范围。SSRTOS 的 MIT 授权只适用于自研部分。

以下 PowerShell 示例以 2048 为起始扇区，连续 32768 个扇区。先查清实际分区。控制器看到的范围包括两个端点。卷内逻辑 0 映射到授权范围首扇区，分区首扇区应当是 FAT 引导扇区。也可从卡的 LBA 0 开始，包含分区表和整个目标卷。

```powershell
$fat = 'D:\Cube\STM32Cube_FW_H7_V1.12.1\Middlewares\Third_Party\FatFs\src'
$opts = @('dual_storage', '--mcu', 'STM32H743ZIT6', '--fatfs', $fat,
          '--card-first', '2048', '--card-count', '32768', '--card-idma')
$plan = (ss new CardDemo @opts --preview --json | ConvertFrom-Json).data
$plan.fatfs
ss new CardDemo @opts --review $plan.review
ss build CardDemo
ss verify CardDemo
```

- 默认 Protected、只读。H7 的第二控制器使用 `--card-sdmmc2`。四线需显式加 `--card-wide`。F407 系列去掉 `--card-idma`，改为具有该总线的具体料号，例如 `STM32F407VET6`。可显式选择 `--card-standard`。F407 与 H743 的参考走线默认 PC8、PC12、PD2，四线另接 PC9、PC10、PC11。请检查板卡的电源、上拉、卡槽和时钟。
- `--card-write` 才会配置写路径和授权。无论是否启用，示例应用只读取根目录中已有非空文件 `SS000000.BIN` 的第一个字节。工作线程首次挂载失败后保持离线。生成器关闭建立文件系统、TRIM 和长文件名，FAT12、FAT16、FAT32 使用 512 B 扇区，未支持 exFAT。
- 队列只传小请求。FatFs、[磁盘回调](../community/storage/ss_fat_card.c)及其静态状态属于独立 SoftRt 应用。参考配置有一个连续授权和一个周期窗口。块回调分组，不把 FatFs 私有缓存交给 DMA。一次请求最多 256 个物理批次和 200 万次轮询，另检查超时和预算。余量不足时结束当前周期任务，下一次释放后在原调用栈继续。只有设备完成和状态确认之后才允许同步成功。取消失败时隔离。已提交到介质的修改不能由客户超时撤销。
- 330 ms 启动余量、8 tick 让出余量和 10 s 客户期限是该示例的配置选择。它们不保证任意介质在窗口内完成。尤其注意 PIO 服务间隔、切窗时的 FIFO 溢出、超时后的写入状态和 FAT 元数据一致性。涉及重要数据时由集成方实施备份和掉电恢复。
- [离线 ARM 核查](../tests/engineering/fat-arm.json)覆盖两种模式、两种卡控制器，检查应用 ELF 中的挂载、读写和格式化符号。[主机镜像](../tests/engineering/fat-host.json)运行真实 FatFs 与生产回调，用模拟系统调用访问合成 FAT12 卷，覆盖多块拆分、文件扩展、重挂载、超时和隔离。可运行 `python tests/engineering/fat_card.py --source $fat --host`。存储卡实体结果仍为 UNKNOWN。

## 可选文件系统的 RAM 验证

已有仓库和开发工具时，指定自己的 [FatFs R0.12c 与 littlefs v2.11.2 源码](../community/storage/README.md)。不需要板卡。下面每条生成命令只接受尚不存在的目录，并按[清单](../tests/hardware/media_fixture.py)逐文件检查输入。生成目录包含第三方源码，应留在本机。

```powershell
python scripts/storage_files.py target/card-fat fatfs $fat
python scripts/storage_files.py target/card-lfs littlefs $lfs
foreach ($p in 'target/card-fat','target/card-lfs') {
    ss build $p
    ss verify $p
    ss test $p
    ss verify $p --simulation
}
python tests/alpha/files.py --fatfs target/card-fat --littlefs target/card-lfs
```

两个项目均沿用双实例示例。控制应用只提交有界请求，`card` 在自己的软实时线程里挂载 RAM 文件系统，`audit` 独立记录。挂载失败就停止受理，客户有截止时间。RAM 回调内没有物理事务，不借出指针。每次写入后卸载再挂载，下一次读取须匹配。FatFs 模型为 128 个逻辑扇区稀疏分配 64 个 512 B 槽，未分配读取零，容量不足拒绝写入。littlefs 模型为 8 个 4 KiB 块。不要把同步 RAM 回调直接替换为轮询外设的代码。

生成时给文件系统命名空间使用 `ss_fs_media.h`。SDK 的 `ss_media.h` 只定义物理块接口。不要把历史示例的同名头原样拼接。两个模型的 MPU 分区采用 256 KiB Flash 布局，**不适用于本轮仅授权前 128 KiB 的实物台架**。运行 `python tests/alpha/files.py` 可检查两种包含顺序、C/C++ 声明及[已保存结果](../tests/alpha/results/storage-files.json)。复核制品时另外检查挂载和适配器符号仅出现于 `card` 分区。模型不给出真实卡延迟、持久性或硬件取消保证。

## H7 双卡

选用支持相应封装的 H7，可单独启用 SDMMC2，也可以和 SDMMC1 并用。SSStudio 的 FatFs 向导可在两路间选择一张卡，CLI 在上述 `dual_storage --fatfs` 命令中加 `--card-sdmmc2`。保留 RAM 审计实例。改接两张物理卡时，另建第二个具名设备与所有者，分别指定扇区范围和读写权限。Standard 的兼容读取入口只适合单控制器。

| 控制器 | 默认 D0、CK、CMD | 四线附加 D1、D2、D3 | 可选复用 |
|---|---|---|---|
| SDMMC1 | PC8、PC12、PD2 | PC9、PC10、PC11 | 本配置 AF12 |
| SDMMC2 | PB14、PC1、PA0 | PB15、PB3、PB4 | CK 和 CMD 可分别用 PD6 和 PD7，D2 可用已引出的 PG11 |

[核对封装和 AF](https://www.st.com/resource/en/datasheet/stm32h743zi.pdf#page=96)。100 脚 V 封装没有 PG11。使用 PB3、PB4 的板卡应使用双线 SWD 并释放 JTAG 和 SWO，保留 PA13、PA14。核查 PA0 与板上按键、PB14/PB15 与 USB 等连接。示例选线不会判断实际电路。

```toml
# hardware.toml 中的第二张卡。把这些信号合并到已有 [pins] 表。
[pins]
PB14 = "SDMMC2_D0"
PD6 = "SDMMC2_CK"
PD7 = "SDMMC2_CMD"

[[devices]]
name = "SDMMC2"
pins = ["PB14", "PD6", "PD7"]
settings = { init=1, read_blocks=1, idma=1, max_blocks=2, card_hz=8000000 }
```

- [RM0433 的总线矩阵](https://www.st.com/resource/en/reference_manual/rm0433-stm32h743-753-and-stm32h750-value-line-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=105)中，SDMMC1 在 D1，SDMMC2 在 D2。共用一个时钟源选择器，设置相同的 `peripheral_hz` 输入目标，卡上分频由各自的 `card_hz` 确定。例如同为 48 MHz 输入，可分别用 24 MHz 和 8 MHz 传输。默认不提速。
- 两者共用状态机实现，各自持有服务状态、所有者、租期、位宽和传输上限。开启内部 DMA 时分别预留 `ss_card_staging` 和 `ss_card2_staging`。一次传输异常只处理指定控制器和它的缓存窗口。不能证明静止时仍隔离，另一控制器可继续推进。总线和内存竞争须由项目评估。
- [双路构建脚本](../tests/engineering/sdmmc_pair.py)与[离线复验结果](../tests/engineering/sdmmc-pair-10f.json)覆盖双 IDMA、逆序声明和 PIO 与 IDMA 混用。双 IDMA 的 Protected 夹具按 256 KiB Flash 布局，编程字节数 132,042 B，不能用于旧 128 KiB 窗口。脚本中的写入配置仅用于编译。实物待验证，两张卡先只读，交替核查不同已知内容，分别中断一侧的请求，再核对另一侧数据、调度和继续接收的能力。任何写入另需明确可破坏区域。

## 四线 SD 卡

F4 SDIO 和 H7 SDMMC1、SDMMC2 的具名卡服务可在原有 settings 增加 `bus_width=4`。SDMMC2 的引脚见上表。F4 SDIO 和 SDMMC1 除 D0、CK 和 CMD，在设备 pins 和引脚表额外选择 PC9/D1、PC10/D2、PC11/D3。若与 SPI、UART、SDRAM 等占用冲突，需先调整分配。使用 SSStudio 或 `ss new ... dual_storage ... --card-wide` 可直接生成六根信号线的配置。未配置宽度的旧工程仍按单线构建。设备表的 mask 位 9 记录四线选择，位 8 独立记录内部 DMA。四线不改变只读默认值、写授权、最大扇区数或应用隔离。

[SD 协议第 4.3.1 节和 SCR 字段](https://www.sdcard.org/cms/wp-content/themes/sdcard-org/dl.php?f=Part1_Physical_Layer_Simplified_Specification_Ver6.00.pdf)要求在传输状态对未锁定的卡执行宽度切换。驱动从单线开始，在 CMD13 后通过带 RCA 的 CMD55 和 ACMD51 读取 SCR。只有能力位、数据计数、完成状态均匹配才发 CMD55 和 ACMD6(2)。回应通过后等待主机空闲，在 [F407 SDIO](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 的 CLKCR 位 11 或 [H743 SDMMC](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 的位 14 写入宽度，再回读并复查卡状态。失败不会继续扇区操作或静默回退。安全退出后重新协商，未确认静止的写入或 IDMA 仍保持隔离。

采用默认静态卡时钟时，以下是数据位的估算。在名义 50/200 kHz 下，每传送 32 字节数据，四线所需纯数据时长约为 1.28/0.32 ms。该计算未包括卡等待、协议开销和软件处理，不能作为吞吐承诺。PIO 需核对服务间隔和 FIFO 余量。H743 的持续传输宜另行评估 IDMA。四线、连续多块和 IDMA 的硬件结果仍为 UNKNOWN，历史单线数据不能替代。模型测试见 [sd/tests.rs](../platform/stm32/src/sd/tests.rs)，交叉构建见 [card_width.py](../tests/engineering/card_width.py)。

## QUADSPI 具名服务与普通识别

```powershell
ss new Sample serial_nor --mcu STM32G474RET6
ss assess board.ioc --enable QUADSPI
ss new Imported serial_nor --ioc board.ioc --enable QUADSPI --preview
ss new Imported serial_nor --ioc board.ioc --enable QUADSPI --review <预览返回的摘要>
```

[serial_nor](../examples/serial_nor) 使用两个保护分区。周期应用只提交请求和取回应，`nor` 软实时线程在自己的窗口内分步读取扇区 0 的前 32 字节。内核没有等待介质的路径。客户端只保留申请、成功和错误计数，不输出介质内容。读写操作受固定范围和独占权限控制。检查实际板卡的 CLK、BK1_NCS 和 BK1_IO0…3 六条线，避免与其他设备冲突。模板给出的引脚只代表复用可行。

- CubeMX 的 G4 `QUADSPI1` 归入同一物理控制器 `QUADSPI`。在 SSStudio 导入时仅启用这个控制器，重算后选 Protected 的专用模板。通用模板的原始访问拒绝结论会保留。IOC 无法证明外接器件型号、供电、上拉或数据布局。未解释的参数须自行复核。
- Standard 可使用索引 0 读 JEDEC，索引 1…64 读 SFDP。该路径不会进入纯具名服务镜像。Protected 需要具名服务、静态缓冲区、软实时预算和明确授权。写入还需 `write_blocks = 1`、可写客户或记录路由、读写权限及对应区间，模板均不启用。
- 介质适配限 W25Q64JV，JEDEC `EF 40 17`，8 MiB，Bank 1 间接 1-1-1 SDR，名义串行时钟至多 1 MHz。C 的 `ss_driver_nor_try` 与 Rust 的 `Device::nor_try(NorAction, ...)` 使用字节地址。读写按 32 字节对齐，擦除按 4096 字节对齐，程序启动或读轮询需 32 字节栈缓冲，其他步骤传空。权限的单位是 4096 字节扇区。标准消息服务用 `ss_service_media_step` 或 Rust `ss::storage::advance_media_try`。不要在同一控制器交错使用直接调用与消息传输。
- [G4 RM0440 §20](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=570) 的 FIFO 为 16 字节，按两条命令完成 32 字节读写。[H7 RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 使用 32 字节 FIFO。所有读取都带指令，避开 [ES0430 §2.6.1](https://www.st.com/resource/en/errata_sheet/dm00500968-stm32g471xx473xx474xx483xx484xx-device-errata-stmicroelectronics.pdf) 的纯数据阶段限制。G4 在写使能前检查两半都无需 0→1，分别检查 WEL、等待 WIP 清零、读回核对。中途取消或部分写入无法确认时隔离。掉电可能留下部分写入，调用方需要保留恢复信息，禁止假定 32 字节写入原子性。
- 98 个可选配置来自 75 个 G4 和 23 个 H7。G431/G441 无对应外设，G491/G4A1 的 32 引脚封装缺 BK1_IO0。未覆盖外部并行映射、双 Flash、Bank 2、四线数据传输、DDR 或通用 NOR 等待时间。[主机测试](../platform/stm32/src/nor/tests.rs)、[八个增量构建](../tests/engineering/qspi-10c.json)和[双实例回归](../tests/engineering/qspi-dual-10c.json)只覆盖记录条件。新驱动的实板复核为 UNKNOWN。

## 静态分频与双介质镜像

选好 CPU、PLL 和外设内核时钟后，执行 `ss platform <项目> --json` 查看 `storage_hz` 下的卡识别、数据和 QUADSPI 串行频率。计算细节见[时钟手册](STM32_CLOCKS.md)。F407 的 SDIO 输入 48 MHz 时，具名服务用最大偶分频 256，名义卡时钟为 187.5 kHz。H7 的 SDMMC1 输入 48 或 100 MHz 时，保守预设仍为 200 kHz。NOR 启动、访问和撤销检查使用同一份分频参数，若读回不符，拒绝继续复用控制器。通过[模型](../platform/stm32/src/nor/tests.rs)和[六组配置](../tests/engineering/storage_clock.py)复核。实际信号和吞吐需要对应硬件。

仅含具名介质的工程不链接无关设备入口。全功能分派和精简分派共用存储授权、事务、取消和恢复逻辑。加入任一通用设备会重新选择分派路径，需复查制品大小。128 KiB 的 H743 双实例样例曾在应用分区前发生[链接越界](../tests/engineering/storage-clock-before.json)。保持相同的六个输入文件，[修复后](../tests/engineering/storage-clock-default.json)只余 960 B 连续空间。扩展项目可在实际容量和允许的地址范围内增加 Flash 预算，示例布局不代表可用空间承诺。其他时钟与混合设备的检查见[增量记录](../tests/engineering/storage-clock.json)。

## SDMMC1 识别与传输分频

这组速率设置也适用于 SDMMC2，两个控制器单独配置。

若已确认支持 IDMA、总线接线和卡供电，可在具名卡的 `hardware.toml` 中试用下列设置。仅有 D0 时去掉 `bus_width=4`。授权范围和写权限仍独立控制，下面配置只读。

```toml
settings = { init=1, read_blocks=1, idma=1, max_blocks=4, bus_width=4, card_hz=24000000 }
```

- `card_hz` 指数据阶段标称频率的上限（400000 至 25000000 Hz）。须能提高默认时钟。保持未填写时识别和数据均不超过 200 kHz。PIO、兼容入口和 F4 SDIO 不接受此提速选项。
- SSStudio 在卡控制器上启用 IDMA 后即可输入上限。核查时钟页的 ID 和 DATA。48 MHz 输入、24 MHz 上限对应 200 kHz 和 24 MHz。使用 [RM0433 的 CLKDIV](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=2442)，选择不超过上限的最快非旁路 SDR 档。若填写 `clock.options.tolerance_ppm`，再用正偏差校核 [25 MHz 默认速度上限](https://www.st.com/resource/en/datasheet/stm32h743bg.pdf#page=196)。例如输入 100 MHz、请求 25 MHz、100 ppm 时选约 16.67 MHz。未填写时只按标称值计算，集成方须提供真实时钟裕度。
- 识别、[CSD 速率检查](https://www.sdcard.org/cms/wp-content/themes/sdcard-org/dl.php?f=Part1_Physical_Layer_Simplified_Specification_Ver6.00.pdf)（TRAN_SPEED 为 `0x32`）、选卡、状态确认和可选四线协商均在低速完成。切换前检查命令、数据、DAT0 忙及 IDMA 占用，切换后核对分频、位宽及流控，更新数据超时。每次新传输前检查硬件设置。失配拒绝发起，安全复位后从识别频率重来。未实现高速 CMD6、DDR 或 UHS。
- 四线 24 MHz 时，2048 B 纯数据约需 171 µs。该算式未计卡忙、命令、CRC、调度和缓存交接。请按芯片修订检查 [ES0392 §2.8](https://www.st.com/resource/en/errata_sheet/dm00368411-stm32h742xig-and-stm32h743xig-device-limitations-stmicroelectronics.pdf#page=27)，包括接收结束位检查限制。见[模型](../platform/stm32/src/sd/tests/ranges.rs)和[四个交叉构建](../tests/engineering/card-rate-10e.json)。实际吞吐、超时和高频可靠性为 UNKNOWN。台架先只读对照同一 LBA 的低速与目标频率数据，随后检查多块停止、移除、恢复以及其他应用的进展。写入另需指定可破坏区域。
