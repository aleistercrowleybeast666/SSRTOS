# STM32 原生 SD 单块读取

已在 F407VE 与 H743ZI 接入实卡。依据[原始对照](../tests/alpha/FOUR_BOARDS.md)及[复验记录](../tests/alpha/FIELD30.md)选择对应制品。外围需稳定的 3.3 V 电源、合适的上拉以及匹配的引脚走线。默认配置不触发卡访问。

本页介绍 Standard 的兼容只读路径。Protected 和具名实例请使用[原生分步存储服务](STORAGE.md)，按控制器设置唯一所有者、文件范围与读写授权。Protected 实卡的授权、撤销和恢复按 B13h 单列，仍属 Experimental。

## 工程接入

运行 `ss new CardDemo sd_read` 创建 [F407VE 只读示例](../examples/sd_read)，再执行 `ss build CardDemo` 和 `ss verify CardDemo`。示例只检查扇区 0 最后的两个字节。H743ZI 可选择 `SDMMC1` 或 `SDMMC2` 及同名前缀的信号。两张卡同时启用分步读取时都要改用[具名实例](STORAGE.md#h7-双卡)。两个目标均拒绝 `ss test`，错误码为 SS512，避免把通用 CPU 模拟器当作卡座。

1. 在硬件页设置启动时初始化并选择“只读扇区”，或写入 `settings = { init = 1, read_blocks = 1 }`。未开启时仍为原识别模式。
2. 使用 Standard、`enforce_permissions = true` 和 100 到 10000 Hz 的周期节拍。只允许一个独占应用，`rights = ["read"]`，`first` 和 `last` 为闭区间扇区号。切换模式时检查原授权，命令号与扇区号含义不同。
3. C 使用 `ss_driver_sd_read_try(id, lba, sector)`，Rust 使用 `Device::sd_read_try(lba, &mut sector)`。输出为当前线程栈上的连续 512 字节。收到 `SS_WOULD_BLOCK` 后由同一线程继续请求相同扇区。低速轮询可能来不及清空 FIFO，示例以 1 kHz 持续推进。只有 `SS_OK` 会写入调用方数据。
4. 整次事务从首个请求起最多占用两个标称秒的节拍，超时按内核时钟计数。硬件错误可能更早返回。线程退出、动态线程回收、应用停机或重启均先取消相关请求。跨节拍只保存受信缓冲区和事务标识，不留用户指针。超时后若继续请求同一扇区，会一次性收到 `SS_TIMEOUT`。无法复位时隔离设备，待生命周期清理再次确认。

## 文件服务

[H743 Rust 示例](../examples/sd_fat)在用户态挂载 MBR 第一个 FAT16/FAT32 分区。只读适配器在首次回调之前检查整个请求的扇区范围与配额，遇到 I/O 错误清空失败请求的输出，不提供写路径。该适配器与 SD 硬件分离，`cargo test -p ss-extensions --features fat` 使用内存盘运行，`ss test examples/telemetry` 用 QEMU 检查跨簇重读。

## 平台逻辑

[控制器实现](../platform/stm32/src/sd.rs)在 SDIO 和 SDMMC1 上使用 PC8/D0、PC12/CK、PD2/CMD，AF12。SDMMC2 默认 PB14/D0、PC1/CK、PA0/CMD，AF9。未指定时钟树时，Standard 兼容只读路径使用单线 200 kHz。具名服务另有[IDMA 数据时钟](STORAGE.md#sdmmc1-识别与传输分频)可选。显式配置时按[静态时钟树](STM32_CLOCKS.md)重新分频。下列是原有复位时钟的示例。F407 取 PLLQ 的 48 MHz 除以 240，H743 取 32 MHz 除以 160。两个平台的响应编码、命令启动、FIFO 可读位和错误位不同。控制器复位只作用于选定的 SDIO、SDMMC1 或 SDMMC2。

- 等待时钟稳定后发 CMD0 和 CMD8，再循环 CMD55 与 ACMD41。只接收 3.3 V 高容量块寻址卡。F407 只在读 R3 时容许命令 CRC 缺失，H743 使用无 CRC 短响应。
- CMD2、CMD3、CMD9 获取标识、相对地址和容量。只识别版本 2 的 CSD，扇区固定为 512 字节。末扇区号为 `(C_SIZE << 10) | 1023`，这样 2³² 个扇区的末地址也能用 32 位表示。
- CMD7 选卡，CMD13 等待传输态就绪，CMD17 按扇区号读取。下一次成功读取前重新查状态。未开放任意命令、块写、擦除、切换电压、切换总线宽度或 DMA。
- 每次轮询最多取八个 FIFO 字。需精确收满 512 字节、块 CRC 通过、传输结束、剩余长度为零且控制器空闲。超时、错误和取消要求先复位控制器。无法确认空闲时必须禁止复用。
- 需要调用方持续推进。低频轮询和高抢占负载可能导致溢出。200 kHz 下单块的纯数据时间为 20.48 ms，未计命令、卡内部延迟和调度。该算式不能用于 WCET。

## 读卡失败时怎样定位

1. 先核对当前固件的控制器、引脚和授权。示例用单线，四线卡座也只使用 D0、CK、CMD。示例对扇区尾的检查失败时，先区分读取失败和内容不符合示例预期。没有 FAT 分区不影响单块读取。
2. 命令阶段无应答或出现 CRC 错误时，将同一张卡换到已知可用的卡座，并用独立程序交叉读取。F4-B 交换后仍失败，同批两张卡在 A 都可读。容量本身不足以解释 B 的故障。不要因此执行格式化。
3. CMD17 已响应后出现 RXOVERR 时，检查服务轮询速度和可运行窗口。F407 具名存储在相应构建中以 100 kHz 初始化，50 kHz 传输。H743 在默认时钟下以 200 kHz 传输，使用硬件流控，按 FIFO 半满条件取 8 个字。两者均检查结束状态与剩余长度，不能假定结束标志完全相同。
4. [实板检查](../tests/alpha/endpoints.py)比较八次 LBA 0 的结果与另一份独立程序的摘要，并要求 LBA 1 被拒绝。它不验证文件系统、热插拔、介质完整性或任意卡的兼容性。连续的单块读没有使用 CMD18 多块传输。

## 验证与参考资料

执行 `python tests/host/sd_read.py` 检查配置和镜像。F407VE 的 C 示例与同时启用 USART2 DMA 的 H743ZI Rust 工程都经过链接后复核。每份镜像有六个反例，分别修改系统调用、设备模式、扇区起点、终点、独占位或引脚并同步重建 BIN 和 HEX。H743 还运行 Lean 配置检查。用 `cargo test -p ss-driver sector::tests` 检查权限、超时、取消和复位失败后的隔离。

运行 `cargo test -p ss-stm32 --all-features sd::tests`。模型覆盖两种命令格式、初始化重试、接收字节序、再次选块、计数回绕、容量边界、超时、CRC、短读、过量数据、异常状态与控制器复位失败。模型无法验证时钟质量、卡兼容性、真实 FIFO 时序、热拔插或布线。

寄存器和响应格式依据 [ST RM0090 的 SDIO 章节](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)、[ST RM0433 的 SDMMC 章节](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 及 [SD Association 物理层简化规范 7.10 的 4、5 章](https://www.sdcard.org/cms/wp-content/themes/sdcard-org/dl.php?f=Part1_Physical_Layer_Simplified_Specification_Ver7.10.pdf)。另核对了 ST 的 [F407 寄存器定义](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/master/Include/stm32f407xx.h)和 [H743 寄存器定义](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-h7/master/Include/stm32h743xx.h)。
