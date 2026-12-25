# 外接设备与板间通信

**当前实板结果**见[四板首轮](FOUR_BOARDS.md)、[复验记录](FIELD30.md)和[制品比对](results/endpoints.json)。实际 CAN 对端是两块 F407，UART 为另一对 F407，卡试验还包含 H743。G474 未接入。以下保留最初 F407/G474 配置的软件验收和接线条件，不能据此推断两块板在这组连线上实测通过。

首次只做软件准备时没有连接外部总线、打开串口或向介质写入。分组测试，不把任意退役控制板默认当作无负载实验板。确认电源、共地、SWD、引脚及对端协议，断开电机、功率输出和其他总线节点。原程序必须允许被覆盖。未接入时不要执行烧录命令。

## 历史接线方案与原判据

以下引脚来自 [F407 配置库](../../platform/database/stm32f407vg.toml) 和 [G474 配置库](../../platform/database/stm32g474re.toml)，参考 [ST F407](https://www.st.com/resource/en/datasheet/stm32f407ve.pdf) 与 [ST G474](https://www.st.com/resource/en/datasheet/stm32g474rc.pdf) 的封装和复用表。它们不代表实际 PCB 走线。目标仅为 STM32F407VET6 与 STM32G474RCT6，16 MHz HSI、Standard、1 kHz tick，测试程序使用内部 Flash 前 128 KiB。旧 F407 板的封装若不同，先更改板型和容量、重建镜像并复核，禁止用同系列识别码代替丝印。

| 组名 | 待确认的连接 | 成功条件 |
| --- | --- | --- |
| `can` | F407 PB8 RX、PB9 TX 接本板收发器，G474 PA11 RX、PA12 TX 接其收发器。确认使能、隔离要求和总线终端。仅连接两端 CANH、CANL 及必要参考地，不将 CANH/L 接到 MCU 引脚 | 经典 CAN，500 kbit/s，标准 4 字节帧。G474 先监听。F407 用 0x123 发起，G474 只用 0x124 回复，128 轮逐帧匹配。两端拒绝 0x125。任一端失败即不收录 |
| `uart` | 两板 PA2 TX 交叉接另一板 PA3 RX，共地，3.3 V 逻辑接口。若任何一端与 ESP32-S3 或其他发送器并联，先换空闲接口并重建，禁止把两个发送器并接 | 115200 8N1。先装 F407 中断接收端，再由 G474 发送 8,192 字节确定序列。每字节比对，无丢失或溢出且 G474 收到 0x06。反映一次连续接收，未承诺无隙线速 |
| `spi_nor` | F407 SPI1，PA4 CS、PA5 SCK、PA6 MISO、PA7 MOSI。模式 0，只接确认支持 0x9F 的 NOR | 单片选内发送 9F FF FF FF，32 次读出相同 24 位 ID，拒绝全零或全一。与器件预期 ID 对照。不会调用擦写命令 |
| `i2c_register` | F407 I²C1 PB6/PB7，独立上拉，7 位地址 0x48，寄存器指针 0x00，允许重复起始和 2 字节大端读取。PB10/PB11 的屏幕不属于这个测试 | 32 轮分步写指针和组合读。需稳定的已知字或固定测试寄存器。若实际器件为变化量，保留原始报告，改用器件对应的独立判据后再验证 |
| `tf_read` | F407 SDIO 单线 PC8 D0、PC12 CK、PD2 CMD，卡座供电和上拉正常。只接支持当前初始化流程的卡 | 按 [sd_read](../../examples/sd_read/README.md) 只读 LBA 0。LBA 1 请求必须因权限被拒绝。8 次整块读取的 FNV-1a 32 摘要一致，另与已知测试扇区比对。无文件系统挂载，无扇区内容落盘 |

`spi_nor`、`i2c_register` 和 `tf_read` 的私有接线表中 `expected` 为设备对照值的十进制整数。缺少时只保留观察，标记 UNKNOWN。FNV 用于发现误采或数据变化，不提供密码学保证。若已有独立导出的 512 字节测试扇区，可在本地对字节序列调用 [fnv](link_check.py)，不要提交原始介质数据。`can` 和 `uart` 的 `expected` 留空值 null，两端独立比对。每次测试完成后恢复既有无外设基准镜像，再换线。

Protected 的 TF 访问另用 `python tests/alpha/media.py f407_tf <新目录>` 所生成的[只读镜像](results/media-builds.json)，按[存储范围](../../docs/STORAGE.md)检查访问、早取消、过期轮询、另一个实例持续进展及设备状态。单独成功的 Standard 读卡不证明 B13h。H743 的 QSPI 历史读回也不替代通用 SPI1 组合访问。

## 现在可以安全执行

```powershell
python tests/alpha/links.py
python tests/alpha/link_check.py
python tests/alpha/link_run.py can --negative
python tests/alpha/links.py --prepare target/new-links --out target/link-index.json
python tests/alpha/link_run.py can --plan target/can-plan.json
```

前两项核对[七份构建结果](results/links.json)和[主机回执](results/link-host.json)。第四项要求新的目录，将生成七份工程、编译、核对独立校验器与烧录预演，未传 `--execute`。新目录中生成的 ELF 必须与对应接线表一致。选项 `--audit` 可重新核对原目录。首次 FDCAN 使用宽范围读权限被 SS316 正确拒绝，修正为逐 ID、逐方向授权。主机 O0 和 O2 各 89 个拒绝检查，另有 50 个接线表拒绝检查。主机替身仅验证端点协议、报告和出错路径，不代表设备时序测试。

## 待人工确认后执行

`--plan` 文件仅供本机使用，填入对应的探针序列号和实际对照值，逐项确认接线后将 `wiring_confirmed` 置为 true。保持其他字段不变。一个文件只对应一组。严禁在未确认的板上自动套用这些参数。

```powershell
python tests/alpha/link_run.py can --projects target/new-links --wiring target/can-plan.json --output target/can-session --execute
```

脚本会在首个写操作前检查两端模型、探针、原始工程和镜像。按顺序烧录、读回，等待有限轮次后停核核对已装载 Flash、故障寄存器、两份已提交报告，再恢复运行。命令异常退出时检查目标是否已恢复并保留失败记录。失败码 10–15 为 CAN、21–29 为 UART、31–35 为组合事务、41–43 为 TF。仅成功提交两端的本轮数据才能判定双板对端。上述程序未加入后台定时任务。另见[三板 12 小时诊断](MONITOR.md)。

## 单独复核 Protected 的同一张 TF 卡

[专用采集工程](results/tf-owner.json)在上述只读项目基础上增加完整性检查。F407VET6 单线 SDIO，PC8、PC12、PD2。控制应用直接访问设备须被拒绝，所有者仅有 LBA 0 读取权限。先尝试越界 LBA 1，再在发命令前取消一次请求，核对旧轮询已失效。三个完整扇区各按 16 个 32 B 的异步请求顺序重组，每一轮摘要须与同一独立对照值一致。同时要求 RAM 日志实例至少完成 48 条记录。只保存报告、校验值和镜像信息。无外置介质写命令。这里检验的是稳定内容，多次读取不构成扇区原子快照。

```powershell
python tests/alpha/tf_owner.py --prepare target/tf-owner
python tests/alpha/tf_owner.py --host target/tf-owner
python tests/alpha/tf_owner.py --plan target/tf-wiring.json
```

目标制品在 128 KiB 内，独立核对授权表、引脚与 SVC 等六处篡改，142 个配置定理。主机在 O0、O2 以越过 tick 回绕的顺序输入复核，分别拒绝 9 个故意异常。另有 23 个接线、时限与报告反例。以上都不是实物卡证据。

仅在确认接线后，用同一个已知的 512 B 测试扇区算出 FNV-1a 对照值。私有 `tf-wiring.json` 的 `expected` 必须填入十进制值，`probe` 和 `wiring_confirmed` 同前。确认前不要运行下行。

```powershell
python tests/alpha/tf_owner.py --project target/tf-owner --wiring target/tf-wiring.json --output target/observed-tf --execute
```

此步骤会真实烧录内部 Flash。采集前预留 125 秒避免在传输期间暂停。失败码 1–9 依次为越权未拒绝、打开失败、回复错误、切片错误、介质内容变化、提交失败、日志失败、故障和超时。未提交、无进展或故障不得记 PASS。仍需分别验证读命令发出后的撤销和静止、写入路径及故障后的隔离。此项不会自动更改 B13h。

## Protected 读事务中途撤销

[withdraw.py](withdraw.py)只生成 A 和 H7 的独立只读测试。卡所有者只有 LBA 0 读权限。对照应用和 RAM 日志服务没有卡权限。每 500 tick 一帧，监督任务、卡、日志分别有自己的 CPU 窗口。测试所有者故意分段暂停轮询，以便观察超时和撤销。没有修改生产 SDK 或调度器。现有早期撤销、转发、双介质和写入后恢复数据见[实板记录](FIELD30.md)。

```powershell
python tests/alpha/withdraw.py --build --root <新目录>
python tests/alpha/withdraw.py --root <新目录> --host
python tests/alpha/withdraw.py
```

前两条需要交叉编译和主机 C 编译环境。最后一条只重放[第二版制品与主机记录](results/withdraw-v2.json)及 20 个拒绝用例。主机运行 48 个应用用例，移除临时副本中的屏障并用受控调用替代 UDF。该替代不覆盖 MCU 异常入口。实板复验先按本文开头的范围核对接线、隔离负载、卡片和探针，并停止该板上的其他实验。下面是**实板写入内部 Flash** 的命令，每次指定一个站点 F4-A 或 H7。制品不一致时需另行复核，禁止借用旧记录。

```powershell
python tests/alpha/withdraw.py --root <已核验目录> --program-and-run F4-A --targets <私有映射> --output <新结果目录>
```

1. 比较四次完整读的摘要和同一张卡的独立裸机摘要。先完成一次读，然后分别在显式取消、自然超时和持有事务的应用异常重启后再读。超时需仅报告一次，旧轮询需返回 STALE。前两项未交付的缓冲区 512 B 均须保留哨兵值。
2. 监督端检查未授权设备访问被拒、7 个阶段依序完成、停止两帧、故障类型和 PC、代数递增、28 次调度与前 27 次独立日志交付。窗口 20 tick，最大调用间隔须小于 520 tick，预算与漏期计数不得异常。
3. 独立的 SWD 采样只读发布标志及命令、响应编号、块长度、数据控制、剩余量和状态。没有读取 FIFO 或上传卡内容。同一采集连接的前后均核对板卡身份，公开材料只存核对结果。按顺序检查 840 份读数。三次暂停分别至少两次观察到前后标志一致、命令在控制器可编码范围内、RESPCMD 完整值 17、块长控制和 512 B 长度相符且剩余量介于 1 和 511 B。`0x080001d1` 的低 6 位也等于 17，不能只用低位匹配。保留状态寄存器，区别仍在传输和控制器已报错但软件尚未完结的情形。抓不到命令时单列 UNKNOWN，即使控制应用完成也不能作为读命令已发出的充分证据。此项不能证明写入中的撤销、掉电原子性或所有介质的静止。

### 撤销试验实测

[第一版镜像](results/withdraw.json)在 H743 两次均完成板内报告。[被拒的被动采集](results/withdraw-incomplete.json)各有 840 组读数，取消、超时、故障三阶段分别只有 1/1/0 和 4/3/0 个候选样本。加密采样后仍缺第三段。复核发现，第一版的阶段标记可能一直保持到后续普通读完成，不能排除采到下一次读取。两份观测都不用于通过判定。

第二版仅修改测试应用和观测程序。请求入队后打开新标记，最多轮询 15 次，每次最多交付至驱动暂存区 32 B，合计不足 512 B。在调用取消、取超时或执行 UDF 之前先使标记失效并执行屏障。分三段各密采 280 次，逐条核对前后标记和控制器读数。首份有效观测还须显示接收活跃且无错误，末份剩余量须小于首份。计划时间只用于选择采样窗口。

|实板|取消 / 超时 / 应用故障的有效采样数|各段剩余字节，首份 → 末份|末份状态|
|---|---|---|---|
|F4-A|14 / 13 / 12|478 → 80、490 → 80、497 → 80|`0x22a060`，RXOVERR 置位|
|H7|169 / 158 / 40|480 → 224、448 → 224、448 → 224|`0x29040`，数据路径仍活跃|

[两次实板执行和完整报告](results/withdraw-read.json)均完成 4 次与裸机参考一致的全块读取、27 次独立日志交付、28 轮监督，最大监督间隔 500 tick，漏期为 0。异常应用停止两帧，重启至第 2 代。F4-A 刻意暂停服务后出现接收溢出，覆盖的是命令已经发出且主机发生错误后的软件撤销。H7 在末份采样时仍有数据在途，未观测到撤销瞬间的每个总线动作。两者均不外推到介质拔出、在途写入、任意卡或有 DMA 的存储配置。B13h 保持 UNKNOWN。

## 区分 bxCAN 提交、仲裁、发送结果和对端接收

`ss_driver_can_send` 的 `SS_OK` 只表示已将请求提交至 0 号发送邮箱。F407 当前配置关闭自动重发。可参照 ST [寄存器定义](https://github.com/STMicroelectronics/cmsis-device-f4/blob/master/Include/stm32f407xx.h)和 [HAL 对完成、仲裁和发送错误的处理](https://github.com/STMicroelectronics/stm32f4xx-hal-driver/blob/master/Src/stm32f4xx_hal_can.c)。持续通信需要应用自行设计序号、应答、超时和重复交付处理。

[双板对照](mailboxes.py)沿用 PB8/PB9、500 kbit/s、96 MHz、ID 0x123/0x124。每板单一可信 Standard 应用，保持权限表和驱动入口。诊断工程明确关闭 MPU，使其能**只读** CAN1 的 MCR、BTR、TSR、RF0R 和 ESR。不能据此推定 Protected 应用能访问寄存器。握手后每个方向 8,192 个带反码的序号。在下一次入队之前记录前一次的邮箱完成结果。双方分别保存成功、丢失仲裁、发送错误、接收四个位图，按序号双向交叉检查。计数相等仍可能有不同的缺帧，必须核对位图。对照试验中观察到的事件不能反推未记录发送结果的早期帧。

```powershell
python tests/alpha/mailboxes.py --root <新目录> --build
python tests/alpha/mailboxes.py --root <同一目录> --host
python tests/alpha/mailboxes.py
```

[制品清单](results/mailboxes.json)含两种优化下的 56 次主机执行结果摘要。主机替代时钟、收发和控制器状态读取，不能代替实板。两端完成所有监测并退出旧发送任务后，仅限本实验隔离总线，确认两支探针和 UID 映射后，可在同一项目目录用 `--program-and-run --targets <私有映射> --output <新目录>` **覆盖两端内部测试区**。先装 B，等待 A 用约定帧开始。无唯一完成标志、FIFO 溢出、接收不符或缺数据均不能声称逐帧一致。

### 双端邮箱实测

[逐帧位图](results/mailboxes-live.json)中 A、B 各有 8,192 次成功入邮箱。A 有 8,192 次 TXOK，B 收到 8,192 帧。B 有 8,186 次 TXOK、6 次 ALST，A 收到 8,186 帧。两个方向的 TXOK 与对端 RX 位图相同，TERR、无法分类、重复、校验错误和接收溢出均为 0。仲裁失败时这次提交没有实际交付。与[12 小时长测](NIGHT.md)的序号缺口分开，不能据此判定其他试验中的每次缺口都是仲裁失败。

## 离线复核故障与邮箱实验

[结果核对程序](after_night.py)只读各自的本地回执。先在新的暂存目录核对，不自动替换历史记录或写入发布目录。两项可分开运行。复核前需保留各自原始输出中的异常和未完成项。若观察失败，实测结果应分开说明，不能用主机反例代替。

```powershell
python tests/alpha/after_night.py withdraw --collect <读卡试验目录> --output <新的暂存文件>
python tests/alpha/after_night.py can --collect <邮箱试验目录> --output <新的暂存文件>
```

核对构建输入、配置、镜像、装载范围、保护状态和停核副本。读卡另核七阶段、独立参照和三组 CMD17 观测。邮箱另核双方启动与读回次序、每个方向的完成和接收位图。它们各自只能支持该次实验条件下的结论。

## 三个 F407 的联合短测

[工程生成与复核](relay.py)共用已经验证的三块独立板卡、HSI 16 MHz、1 ms tick。沿用[原接线](FOUR_BOARDS.md)，关闭 B 的 SDIO，C 的无线功能、GNSS 和受损 IMU 均不启用。每次只允许独立可复核的三块目标。单独记录实验，不能接续长测。

* A 使用 Protected 的三个分区。保留单线 SDIO 应用独占的 LBA0 只读授权、控制应用与独立的内存日志。每 500 ms 提交合成序号并在下一帧核对应答。只传合成值，卡扇区和摘要不进入总线。
* B 使用 Protected 单应用，40 tick 窗口，应用与线程预算 30 和 24 tick。收 CAN1 的 0x123，向 USART2 发字节，接收中断入队，在后续调度中收取并校验。随后向 I²C2 的 0x3C 发送两列低亮图案，写入完成后再用 0x124 回应。末尾关屏。仅核对协议，不推断可见效果。
* C 使用独立的可信 Standard 对端，限 PB10/PB11 的 USART3。按两字节前导同步，记录同步前异常次数。每次先核对序号再返回变换值。此专用寄存器访问不能用于 Protected 或推广为通用 USART3 支持。
* 判据为三端精确 48 次收发、同摘要、首末间隔 23000–24000 tick、最大间隔小于 600 tick。A 和 B 不允许预算耗尽或漏期，A 必须按 500 tick 节拍重组 3 个与裸机参照相同的块并收到 48 次日志确认。B 必须完成 48 次数据更新。C 不检查 Protected 预算，其辅助计数仅为同步前异常数。

```powershell
python tests/alpha/relay.py
python tests/alpha/relay.py --build <新目录>
python tests/alpha/relay.py --prepare <同一目录> --output <新的暂存文件>
```

[修订后制品和主机记录](results/relay-builds-v2.json)仅覆盖构建、配置和两种优化下的 32 次主机协议试验，未替代硬件。主机替换外设访问和时钟，不执行目标调度。三板都结束原任务且仍满足接线和供电条件时，才可执行以下**覆盖内部测试固件**的操作。脚本按 C、B、A 顺序装载，仅触及各板内部 Flash 前 128 KiB。安装前与擦除前分别核对实体绑定。A 发送后不重发缺失的帧，各终点单独读取。

```powershell
python tests/alpha/relay.py --program-and-run <工程目录> --targets <私有映射> --output <新采集目录>
python tests/alpha/relay.py --collect <新采集目录> --output <新的暂存文件>
```

### 首次失败、修复与独立复验

1. [原制品](results/relay-builds.json)在[第一次联测](results/relay-failed.json)中未通过。B 报 11，表示 OLED 初始化失败。A 已发第一帧，等不到回应报 5。采集时 C 未收到同步字节，未提交完成标志。不能仅凭 A 端错误判断 CAN 故障。
2. [单独的 B 板诊断](relay_display.py)保持 HSI、O0、原权限和调度参数。每个周期只发一笔相同设备的写请求。[记录](results/relay-display.json)显示 13、13、9、5、3 B 均成功开始后在 6 或 7 次轮询内返回 `SS_TIMEOUT`，2 B 关屏完成。原始 I²C 时限 6 tick 在该配置下不足。原应用没有逐步状态，不能确认它失败的确切字节。
3. 只修改 B 测试应用。按完整命令边界把初始化拆分为 9 B 和 5 B，分两个作业发出。每笔允许 18 tick，主机协议、应用预算 30 tick、线程预算 24 tick、窗口 40 tick、最多 96 次轮询和 48 轮交付要求保持不变。主机另查启动拒绝、阻塞撤销、初始化命令序列与作业边界。原 6 tick 配置仍作为失败记录，不能据此承诺任意屏幕的响应时间。
4. 修订版首次安装 C 时烧录中断，未进入联测。[停止核查](results/relay-interrupted.json)两次读回一致，两个装载段均为空白。下一次使用较低的 SWD 速率独立编程，全部重新核验。未修改保护配置。
5. [完整复验](results/relay-live.json)三端各 48 次收、发，摘要相同。A、B、C 首末间隔分别 23,500、23,560、23,309 tick，最大间隔 500、520、515 tick。A 重组 3 块并收到 48 次日志确认，B 完成 48 次 OLED 更新并发出关屏命令。A、B 均无预算耗尽或漏期。C 的辅助计数为 0。固件只发送合成数据。离线运行 `python tests/alpha/relay.py --replay` 核对原失败、诊断、修订范围、独立复验及 44 个拒绝用例。
