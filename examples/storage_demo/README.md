# H743 板载 SPI NOR 只读示例

在鹿小班 LXB743ZI-P1 的 STM32H743ZIT6、U6 W25Q64JV 上验证。以 Standard、HSI 64 MHz、关闭指令与数据缓存运行。控制器采用 QUADSPI 间接访问、单线 SDR、24 位地址。PG6 为片选，PF10 为时钟，PF8 / PF9 / PF7 / PF6 依次为 IO0 至 IO3。请先对照实际电路。

```powershell
ss new D:\Projects\NorRead storage_demo
ss build D:\Projects\NorRead
ss verify D:\Projects\NorRead
```

也可在 SSStudio 新建 `storage_demo`，检查 Hardware 中的 `archive` 绑定与引脚，在 Code 中查看 `storage.c`，在 Build 中执行构建和核查。保留模板原有的板级配置，不使用无外设工程的自动换芯片功能。

唯一应用 `archive` 通过受支持的 `ss_driver_qspi_identify` 取得三次 JEDEC ID、SFDP 头和参数，再由项目内的 `w25q64.c` 轮询状态并两次读取末尾 4096 字节。普通模板只含读命令。`readonly.c` 不改变存储器。两次比较空白、指定标记或其他三种分类，`other` 不能证明任意未知数据逐字节相等。状态报告只公开计数、分类和器件信息。

该板级访问器直接操作控制器，仅用于单一可信应用的 Standard 平坦地址空间。设备授权表中的 read 描述官方识别接口。这里没有 MPU 强制的外设独占，也没有给 Protected 开放裸寄存器访问。引脚冲突、供电、总线波形、掉电原子性和寿命需由集成方另行评估。

[只读结果](../../tests/acceptance/validation/storage_demo.json)记录了 `EF4017`、8 MiB 和两次 `other`。另有[明确授权的独立台架实验](../../tests/hardware/README.md#h743-外置-nor)验证 16 字节标记在 MCU 复位后保留。该试验只操作一个空扇区。后续[独立的 littlefs 工况](../../tests/hardware/README.md#h743-两扇区-littlefs)覆盖两个经授权、预先确认为空的扇区。两项均未做断电实验。

寄存器和命令依据 [ST RM0433 QUADSPI](https://www.st.com/resource/en/reference_manual/dm00314099-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=883) 和 [Winbond W25Q64JV 指令表](https://docs.rs-online.com/a5ba/0900766b81703f88.pdf#page=23)。固定了此次实物的参数表版本，其他等容量型号可能明确返回 `SS_UNSUPPORTED`。
