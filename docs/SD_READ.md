# STM32 原生 SD 单块读取

目前有寄存器模型与 Thumb 交叉构建证据，尚未接入真实卡座。外围需稳定的 3.3 V 电源、合适的上拉以及匹配的引脚走线。默认配置不触发卡访问。

## 平台逻辑

[控制器实现](../platform/stm32/src/sd.rs)使用 PC8/D0、PC12/CK、PD2/CMD，AF12，单线 200 kHz。F407 取 PLLQ 的 48 MHz 除以 240，H743 取 32 MHz 除以 160。两个平台的响应编码、命令启动、FIFO 可读位和错误位不同。控制器复位只作用于选定的 SDIO 或 SDMMC1。

- 等待时钟稳定后发 CMD0 和 CMD8，再循环 CMD55 与 ACMD41。只接收 3.3 V 高容量块寻址卡。F407 只在读 R3 时容许命令 CRC 缺失，H743 使用无 CRC 短响应。
- CMD2、CMD3、CMD9 获取标识、相对地址和容量。只识别版本 2 的 CSD，扇区固定为 512 字节。末扇区号为 `(C_SIZE << 10) | 1023`，这样 2³² 个扇区的末地址也能用 32 位表示。
- CMD7 选卡，CMD13 等待传输态就绪，CMD17 按扇区号读取。下一次成功读取前重新查状态。未开放任意命令、块写、擦除、切换电压、切换总线宽度或 DMA。
- 每次轮询最多取八个 FIFO 字。需精确收满 512 字节、块 CRC 通过、传输结束、剩余长度为零且控制器空闲。超时、错误和取消要求先复位控制器。无法确认空闲时必须禁止复用。
- 需要调用方持续推进。低频轮询和高抢占负载可能导致溢出。200 kHz 下单块的纯数据时间为 20.48 ms，未计命令、卡内部延迟和调度。该算式不能用于 WCET。

## 验证与参考资料

运行 `cargo test -p ss-stm32 --all-features sd::tests`。模型覆盖两种命令格式、初始化重试、接收字节序、再次选块、计数回绕、容量边界、超时、CRC、短读、过量数据、异常状态与控制器复位失败。模型无法验证时钟质量、卡兼容性、真实 FIFO 时序、热拔插或布线。

寄存器和响应格式依据 [ST RM0090 的 SDIO 章节](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)、[ST RM0433 的 SDMMC 章节](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 及 [SD Association 物理层简化规范 7.10 的 4、5 章](https://www.sdcard.org/cms/wp-content/themes/sdcard-org/dl.php?f=Part1_Physical_Layer_Simplified_Specification_Ver7.10.pdf)。另核对了 ST 的 [F407 寄存器定义](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/master/Include/stm32f407xx.h)和 [H743 寄存器定义](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-h7/master/Include/stm32h743xx.h)。
