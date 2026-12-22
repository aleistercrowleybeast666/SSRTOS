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

### 同一实例的三路记录和另一实例的重复故障

[混合记录](results/mixstore.json)是单独的 QEMU netduinoplus2 工程。复用 `dual_storage`，由[测试源](mixstore)替换三个应用的 C 文件。只允许仿真编译。外设为 RAM 介质，处理器是 STM32F405 代理。本测试不碰触实际存储、不证明掉电一致性或计时上界。

```powershell
python tests/alpha/mixstore.py
python tests/alpha/mixstore.py --run target/mixstore-run --out target/mixstore-run.json
```

第一条离线检查并拒绝 11 个被改动的结果。第二条在新目录运行一个正例和三个独立对照，需要指向本版 SDK 的 CLI、目标工具链、Lean、QEMU 和 Arm GDB。结果中 `success.log` 是程序退出与异常计数，下面的数字是程序内部逐轮核对的断言值，不能当成外部独立采样。正例核对 140 个配置定理、三个应用的镜像、两个独立预算和全部输入。

| 48 个完整帧 | 通过条件 |
|---|---|
| `control` | 每帧必须先看到上一帧 `audit` 的确认。持久化提交不得阻塞监督工作。第 49 帧收尾。 |
| `card` 样本请求 | 第 2、10、18、26、34、42 帧，在工作线程接到请求时执行未定义指令。监督方核对每次现场并启动下一代。重建时首字节必须清零。合计 29 次成功、6 次超时、结束时无挂起请求。 |
| `audit` 故障、实验数据与日志 | 每路 4 个循环记录位置，单条 64 B 分两步。故障优先，其次二进制，再日志。6 次故障各写完 1 条。二进制队列容量 1，每帧接收一条、拒绝一条，逐字节核对全部 48 条的负载。 |
| 日志溢出与满盘 | 容量 2，每帧提交 3 次，严格核对最后 2 条的记录号及顺序。第 6 帧故意让一条的后半段返回 `NO_SPACE`，合计 95 条完整、1 条部分。其他队列不应损坏。 |

正例终止记录为 `RESULT 0 FAULTS 6`。调低二进制优先级、放大其容量、漏掉满盘注入这三份对照分别在程序内返回 32、14、34，最后一份此前已发生一次异常。CLI 均应报告 SS508，不能仅按退出非零判定成功。失败镜像不作为有效成品。对照值核对来自每个实验的仿真调试记录，公开包不带本机目录和调试器命令行。

## 原生介质与实板

`python tests/alpha/media_check.py` 验证主机适配器的读改写、取消、部分回读与 31 个拒绝条件。`--integration` 另生成并核查五个目标镜像。每份镜像在临时副本中分别改动 SVC、控制器、权限三处和引脚，连同 BIN 和 HEX 重建后要求独立校验器拒绝。另运行 `cargo test --locked -p ss-driver -p ss-stm32`、`python tests/host/sd_read.py`。旧 QSPI 夹具最初意外继承串口参数，已显式使用原识别模式 0，保留对旧模式的回归。旧 SD 构建期间变动 SDK 触发 SS453，重新稳定输入后复验。双介质工程最初超出 128 KiB，审计分区实占 3200 B，显式分配 4096 B 后完成核查。写入镜像只构建，未接探针。见 [五个制品](results/media-builds.json)。

`python tests/alpha/store_board.py` 离线重放[三板采集](results/storage-boards.json)。本组输入由 [SDK 差异](results/sdk-01-media.json) 绑定，覆盖新增和改动文件。每个项目只使用目标内部 Flash 的前 128 KiB。独立核对程序段读回、板号、工具、配置、两次暂停复制一致、提交首尾、轮次、SysTick、VTOR 与 CFSR。`words` 顺序为魔数、首提交、轮次、tick、成功数、错误数、已写日志、已写故障、转存数和尾提交。一次暂停的两次复制仅用于传输一致性。

|目标|工况|轮次|成功请求|错误|日志|故障转存|
|---|---|---:|---:|---:|---:|---:|
|F407VE|RAM 存储应用执行一次未定义指令后由监督方启动|643|637|2|642|1|
|G474RC|RAM 存储应用一次超预算后由监督方启动|497|491|2|496|1|
|H743ZI|受权 W25Q64JV 只读，另一路 RAM 日志|794|792|0|793|0|

两组故障注入均造成客户端未完成或拒绝的可见错误，客户端恢复后继续完成往返。H743 无权的客户直接发起读必须遭拒。所有者开始后立即取消，旧轮询必须返回过期，随后单次读 32 字节，遍历已核准空白扇区 `0x007000..0x007fff` 并逐字节核对 FF。未写入 NOR，未连接 TF。该取消发生于实际总线命令之前，仅寄存器模型覆盖部分在途失败情形。B13h 保留 UNKNOWN，判据及权限见 [存储说明](../../docs/STORAGE.md)。

## F407 ADC 与 I²C 交叉核对

`python tests/alpha/adc.py` 离线重放[原始三段读与已提交报告](results/adc-witness.json)和[停核拒收](results/adc-open.json)，并用 79 个单字改动检验判定。实验使用 `adc.make`，保留原有分区、计时器、ADC1 内部通道 17、权限拒绝与 VREFINT 范围判据。仅在监督应用增加[板内见证](adc_witness.h)及 I²C2 PB10/PB11 地址 0x3C 独占写。第一次使用旧名的烧录预检因接线变化被 SS730 拒绝。新实验 `adc_oled_witness` 单独生成与核对，不替换无引脚的 `bench_adc_window`。

* 500 Hz，40 tick 一轮，HSI 16 MHz。监督者在下轮发布前检查完整 92 B 的 FNV-1a、首尾提交、轮次、固定 23 字对照区和哨兵。FNV 用于检测意外变化，不提供完整性安全保证。第 549 轮在独立地址保留完整副本。该轮原始值 1489，重算摘要匹配，不能据此重建历史异常时的物理读数。
* 通过分步 I²C 发送两组设置、采样摘要及关屏命令，合计六次启动与轮询成功。设置与关屏均含 `AE`，无点亮命令，未验证屏幕可见内容或 I²C 重复起始组合读取。没有任何外部写 Flash 操作。
* 1 MHz SWD。`live` 的每行依次为固定对照区 23 字、提交字、报告 23 字、提交字、固定对照区 23 字。地址分别为 `0x20018000` 和 `0x20018060`。固定区 2,208 个读数中 1,300 个错误，均为 `0x080001d1`。48 组均有对照错误。按报告自身分类有 33 组无效、8 组存在零提交、2 组跨提交、5 组表面完整。这 5 组也不能接受。无探针标识或本机路径。
* 第一次停核抓到第 918 轮未提交，**拒收**。第二次第 1208 轮已提交，两次暂停复制一致，板内已校验前 1207 轮，错误标志为零，CFSR 为零，原始值范围 1484–1540。`result=PASS` 只覆盖停核副本、I²C 有界写及板内一致性。停核会改变时序，不能拿本次读数作耗时界。
* 这表明在线读取可能返回与发布者无关的值，单凭突发读中的失败码不能判定驱动故障。开放提交与跨提交仍须按协议拒绝。尚未定位到具体的芯片、探针、低功耗或工具因素，不能排除未覆盖的驱动问题。C09 继续 UNKNOWN，A22c 只增加特定设备写入证据。

### C09 空闲指令对照

`python tests/alpha/adc_idle.py` 重放[成对观测](results/adc-idle.json)，含 209 个改动拒绝对照。默认不连接探针。`--stage <空目录名>` 使用独立 SDK 副本生成测试镜像，`--compare <副本目录> <adc.make 原版的已构建目录>` 逐段比较 ELF 和 BIN、应用、配置、工具及 SDK 输入。台架工具目录需为原样副本，不含历史字节码。`bench` 仅由显式台架调用，校验器没有烧录入口。测试镜像不可发布，不导入普通应用或正式内核。

1. 预先读取不同配置的 Standard 自检，48 次采集前后各 23 个 Flash 向量字全部相符。8 次首尾轮次不一致，不能将运行中一次读取当作原子快照。此对照与 ADC 的 SRAM 读取条件不同。
2. Protected 使用上面的 `adc.make` 和相同 1 MHz SWD 读法。原始 BIN 和隔离 BIN 均为 124,132 B，唯一变化是 `0x08000616` 的 `30 → 00`，即 `ss_arch_idle` 入口的 `WFI → NOP`。顺序为先 NOP 再 WFI，分别重新启动。在每组两端再读取一次 DHCSR。[Arm CMSIS 的 S_SLEEP 位定义](https://github.com/ARM-software/CMSIS_5/blob/develop/CMSIS/Core/Include/core_cm4.h#L1216-L1217)为第 18 位。同板两次 DBGMCU_CR 读数均为 7。
3. NOP 读得 40 组完整、6 组开放、2 组跨提交。2,208 个常量参考字均匹配。WFI 下 1,278 个参考字均错读为 `0x080001d1`，该值与本 ELF 的 `ss_kernel_thread_exit` Thumb 地址相同。48 组全部受影响，表面完整的 5 组也拒收。WFI 前后 31 / 27 次读到 S_SLEEP，其中有 7 组两端都未读到 S_SLEEP 却仍损坏。状态采样不能覆盖传输中间的时刻。
4. 两次最终暂停的报告均为第 599 轮，先前 598 轮板内无粘滞错误，冻结的第 549 轮、两份读回、摘要与 I²C 完成数均通过。恢复原 Standard HSI 镜像后逐段读回，暂停快照从 655 到 704，CFSR 为零。

对照支持在线错读与空闲休眠相关。改变空闲循环也会改变时序与总线利用率，尚不能将原因唯一归于探针、MCU、传输或采集器。不得只过滤两端状态位或以永久忙等规避。C09 维持 UNKNOWN。后续在相同 WFI 镜像上分离适配器和采集工具变量，以固定区零错误、连续完整提交和内部摘要一致为复验条件。

## 按变更复验

旧版 `tests/acceptance/validation` 的 139 组目标与三板控制器复验共 142 组。`lineage.py` 按摘要串起旧清单、[存储服务差异](results/sdk-01-media.json)和当前 282 个 SDK 输入。旧版哈希只用于复核旧记录。`refresh.py <旧版工程根目录> <新目录>` 按清单复制源码后执行 build 和 verify。原实验目录由台架保管。公开仓库可直接执行以下离线复算，复算不会重新编译、连接探针或当作第二次物理实验。

```text
python tests/alpha/lineage.py
python tests/alpha/alpha_delta.py
python tests/alpha/retest.py --negative
python tests/alpha/objects.py
python tests/acceptance/host_evidence.py --current
```

* [构建差异](results/rebuild.json)以 SDK 提交 `9c45fd8` 为比较基线。逐项比对工程、配置、时钟、工具、根目录规范化编译命令、模式、RAM、证明计数与最终 ELF、BIN、HEX。101 项三种制品均相同且原始设备判据有效，41 项发生变化，均有[重新烧录和核对结果](results/retest.json)。本批只写目标内部授权区，不触发外置 Flash 历史写入。F407 两个内存文件系统后端含独立 QEMU 与实板结果。H743 含缓存开启的 DMA 在途取消和重复采集。
* 8 次未接收的采集全部保留，三次未取得完整发布，两次 SSBT1 不完整，三次 H743 调试停止超时并伴随工具提示 3092511。重新采集使用相同镜像，拒收样本不作成功计数。不能由工具提示直接确定根因。118 个负例校验旧 ELF、旧输入、错误匹配、缺少重复和失效的 DMA 见证。
* [指令检查](results/objects.json)覆盖 55 个 Protected 镜像、155 个应用、176 个线程、7,515 条检查范围内指令及 315 个负例。属于入口、分区和指令约束检查，未证明任意机器指令的功能或执行时限。
* 移植源检查首次在 SVC 126 的旧路由匹配处失败。现在对 126 和 155 的组合分支、独立缓冲区及汇编入口进行检查。[静态结果](results/ports.json)只覆盖列出的移植，F103 Protected 仍明确拒绝。[DMA 模型](results/dma_model.json)按新增介质文件及移植检查输入复跑，4,399 行的行为结果未变。原主机批次保留，[补充批次](results/host-update.json)替换六项当前证据。历史 130 次中保留一次失败，最新 93 条命令满足各自判据。单独的 Alpha 测试未并入这个数字。

## 可迁移构建和开发工具

- [跨目录比较](results/relocation.json)覆盖 G474 Standard 定时器和 F407 Protected 预算样例。`python tests/alpha/relocation.py` 复核记录，并在主机运行 30 个编译命令差异反例。`--reference target/alpha/rebuild` 在不同路径重建并比较，要求规范化命令和 ELF/HEX/BIN 一致，新增头文件后验证必须返回 SS454。
- [本地预检包](results/desktop.json)的 1,718 个清单文件来自 `227015c`。在独立的中文空格路径运行。校验前后文件、PowerShell 工具发现、49 个入口、15 项 WebView2 操作和 VS Code 隔离用户安装，核对 23 条命令、242 个签名及受限模式。最初的汇总漏取独立签名进程的输出而拒收，现分别记录。`python tests/alpha/desktop.py` 重放这一次安装。最终压缩包另行检查，不能把预检包摘要当作最终下载校验值。
- [STM32 入口](results/templates.json)用包内 CLI 和无工程目录的环境运行 `tests/host/all_examples.py --stm32 --temporary`。43 个目标、38 个 CPU 仿真、5 个预期的 SS512 拒绝。与上一清单相比 68 行全同，11 行变化，2 行新增。每个制品都由包内工具重新核对。旧断言只允许 42 个模板，首次在枚举时失败。新断言要求新增 dual_storage 且保留原有实板专用清单。
- [15 项应用检查](results/applications.json)绑定上表 4 份镜像。C Shell、Rust 控制台和多应用控制分别验证 51、54、40 个仿真串口请求。另有 17 个镜像拒绝、28 个记录解码拒绝及 12 个记录表 ELF 拒绝。`python tests/alpha/templates.py` 同时检查这两份记录，未连接串口或 CAN。
- [14 项受影响检查](results/host-current.json)另由 `python tests/alpha/host.py` 核对。工作区启用全部功能，279 个测试通过，零失败、零跳过。包括 Clippy、格式、授权、服务、Rust SDK、编辑、制品范围和增量复核。新跑使用 `--run` 和未使用的输出目录。首次收集或重新评审时使用 `--collect`。请勿覆盖原始记录。

### 独立安装后上板

[安装烧录记录](results/installed.json)延续上面的预检包。清除开发树 SDK 环境和搜索路径，使用包内 `ss new` 按确切料号生成 minimal，验证后改为随包提供的 `bench_core` 工程，包括源、硬件和系统配置。用同一套 CLI 和 `ss-verify` 构建及核对，三个 ELF、BIN、HEX、工具链、输入、规范化编译命令均与本轮重建相同。`installed.py --prepare <预检包> --work <新目录>` 只重做此段。正常用户使用最终分发包时无需此预检包或台架。

实板步骤单独执行。按固定探针和芯片核对，只用 HSI、Standard、内部 Flash 前 128 KiB，确认试运行和真实烧录参数一致，未改保护配置。经 CLI 写入、读回、短时间观察，F407、G474、H743 分别前进 423、315、422 轮，CFSR 均为零。保留芯片类型、装载范围、镜像摘要与 RCC 等寄存器，移除探针标识。`python tests/alpha/installed.py` 离线复核，不连接设备。此次真实烧录使用安装后的 CLI。SSStudio 和 VS Code 只验证至同一 CLI 的烧录预览。

### B13h 只读命令提交后的异常恢复

[H743 记录](results/nor-revoke.json)固定 `e474cc3f7d97`、内部 HSI 64 MHz、Protected 500 Hz。F407、G474 不参与这一项。只有 `card` 分区有板载 W25Q64JV 第 7 扇区读权限，读第 6 扇区先被拒绝。无写权限、DMA 或编程擦除代码。使用 `python tests/alpha/nor_revoke.py --prepare <新目录>` 只构建和做制品反例。`--negative` 离线核查两次原始观察和一次复验，拒绝 29 种不一致记录。

1. [专用线程](nor_card.c)分七个作业推进到读指令发出。控制器间接读地址 `0x7000`，CCR `0x05002503`，DLR 31。暂停检查时 SR `0x2026`，FLEVEL 32、BUSY、FTF、TCF 置位。采集不读 DR。驱动尚未交付数据。该实验没有捕获串行线上正在发送的某一位。
2. tick 800 执行 UDF 0。现场 PC `0x0801c1f6` 已对照实际 LOAD，异常状态 `0x10000`。监督应用核对第 1 代已停后启动第 2 代。旧轮询返回 `SS_STALE`，预填的 32 个字节保持不变。不能确认静止的路径须持续拒绝新访问，本次没有走到该分支。
3. 三次读回均为 52 轮控制、51 条日志、1 条转存故障、32 次成功新读、零客户错误。最终地址 `0x7400`，控制器空闲、FIFO 空、无传输错误。调试器暂停过处理器，时延不能由本试验推算。仅证明这一平台、此配置下的待交付读取被撤销。

保留第一次离线拒收。最初错误地要求满 FIFO 时 BUSY 清零。按 [ST H743 寄存器定义](https://github.com/STMicroelectronics/cmsis-device-h7/blob/master/Include/stm32h743xx.h)和[驱动](../../platform/stm32/src/nor.rs)修订，请求阶段明确要求 `0x2026`。第二次脚本误将完成位 TCF 置位当成空闲必要条件。驱动排空后可清除它，实测前两次结束状态为 2 和 0。第三次在同一镜像上重新复位，末次采样延后 60 ms，观察到 0。三份原值均保留，按同一规则要求空闲、无错误、无积压，末态仅允许 0 或 2。编程、擦除、更换介质和无法静止后的实物隔离保持 UNKNOWN。

[恢复 HSI 的采集](results/after-nor.json)中，首次第二个暂停点超时，SS721。工具提示 3092511，根因未定。保持同一烧录结果，重复观察前进 422 轮，CFSR 为零。额外采集没有覆盖最初的三板安装结果。

### 三板示例和存储仿真的版本迁移

`scripts/prepare-examples.py` 原来读的是旧 SDK 的 `board_inputs`。用 G474 的 multiboard 新工程复现 `different SDK or tools`。现在按 `retest.full_set` 检查旧记录、逐制品比较与实际重验。以新目录重建 3 个 Protected 参考工程、F407 屏幕和 H743 只读 NOR 工程，5 项规范化命令与最终制品全部匹配。平台、具体产品的判定保持原值。

[复验记录](results/development.json)另保留 `4836315` 的 QEMU 输入差异和当前 SDK 的预算、异常、移除、Rust 工作线程四例。四个重复工况的服务表、镜像及日志全同。正常工况已由安装包的双实例模板复验，复用该条。`python tests/alpha/development.py` 还复核五个原生介质配置的配置证明、扇区权限及制品身份。文件系统是独立后端，实物卡和写入结论不能由这些构建给出。
