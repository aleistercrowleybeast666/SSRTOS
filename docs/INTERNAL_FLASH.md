# 片内 Flash 数据分区

这是可选的原生数据存储接口，适合维护标定值、设置快照、掉电后再读的小记录。默认 `FLASH` 只提供固件区授权读取。SDK 不会为固件升级、引导分区或已有用户数据自动预留空间。没有物理擦写验证的配置均为 Experimental。

## 给数据划出空间

1. 在硬件页将可用 Flash 限制到固件及未来增长需要的整个范围。确认单板引导、备份、应用双区、校准页及其他工具的擦写布局。必须保留独立的数据区，不能只凭当前 BIN 较短推断空闲页。
2. 在 SSStudio 外设页添加 FLASH，展开“片内 Flash 数据区”，手填绝对起点、长度、保证电源下限、维护或独立 Bank 模式及所有者。“填入分区和独占读写授权”只编辑草稿。也可以直接修改下面两份配置。核对固件上限、所有者和范围后保存。
3. 执行 `ss validate`、`ss build`、`ss verify`。查看 `.ss/build/image.json` 的 `internal_data` 和同目录报告。工具会对照配置复核链接的 FLASH_REGION 七个字段及实际授权。验证无法判断板上是否有其他固件使用该区域。

以下示例只用于说明格式。假定 H743ZIT6 的 2 MiB Flash 按默认方式映射，固件完全保留在 Bank 1，Bank 2 最后一个扇区确实可用。开发者须自行确认具体工程的空闲空间和电源条件。

```toml
# hardware.toml 顶层
flash_bytes = 1048576
dcache = false

[[devices]]
name = "FLASH"
settings = { init=1, write_start=0x081E0000, write_bytes=131072, maintenance=0, vdd_min_mv=3000 }
```

```toml
# system.toml 对应 [[apps]] 内的权限
permissions = [
  { device="FLASH", first=0x081E0000, last=0x081FFFFF, rights=["read","write"], exclusive=true }
]
```

仅开放已启用设备权限、使用周期节拍的平坦 Standard，独占权限必须覆盖整个数据区。要求原生管理控制器，单独的固件读取授权不能写固件。启用第三方后端、MPU、Protected 或 D-cache 时拒绝数据区写入配置。库不改选项字节、保护、启动地址和 Bank 映射，不提供全片擦除。这里的独占是开发框架约定。对同一地址的任意特权直接访问仍由工程负责。

| 已适配的控制器 | 擦除单位 | 编程单位 | 写入配置 |
| --- | --- | --- | --- |
| [F103 8/B](https://www.st.com/content/ccc/resource/technical/document/programming_manual/10/98/e8/d4/2b/51/4b/f5/CD00283419.pdf/files/CD00283419.pdf/jcr%3Acontent/translations/en.CD00283419.pdf#page=10) | 1 KiB 页 | 2 B | 维护线程，硬件须有 HSI 就绪 |
| [F405/F407](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) | 前 64 KiB 为 16 KiB，随后 64 KiB 为一个扇区，其余为 128 KiB | 4 B | 维护线程，分区限一种扇区大小 |
| [G474](https://www.st.com/resource/en/reference_manual/dm00355726-stm32g4-series-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=147) | 2 KiB 页 | 8 B | 需要 DBANK=1 且非交换映射，B/C 限标称容量前半，E 另开放 Bank 2 |
| [H743](https://www.st.com/resource/en/reference_manual/rm0433-stm32h743-753-and-stm32h750-value-line-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=148) | 128 KiB 扇区 | 32 B | 非交换映射，G 限标称容量前半，I 另开放 Bank 2 |

所有模式要求明确声明 2700 至 3600 mV 范围内的**供电下限**。声明不能替代电源设计。F4 时钟计划如果也声明供电下限，两处须一致。硬件报告的容量较大不会扩大标称容量。F4/G4 的片上 Flash 加速缓存按操作保存、暂停、复位并恢复。H7 内核 D-cache 在这里应当关闭。

- `maintenance=1` 允许同 Bank 的维护。只能配置一个静态维护线程，不能附带周期、截止期、时间预算、调度窗口或看门狗。擦写可停顿取指及中断处理。软件忙超时依赖实际送达的节拍，不能据此推断 5 秒墙上时间保证。
- `maintenance=0` 用于已建模的独立 Bank 2。固件和常量的完整链接区必须在 Bank 1。禁止调试器、DMA 或其他线程并发直接读取写入区域。未证明跨 Bank 总线干扰或服务延迟上界，不承诺板级硬实时性。

## 异步调用顺序

| C 入口 | Rust 入口 | 约定 |
| --- | --- | --- |
| `ss_driver_flash_layout` | `Device::flash_layout` | 返回字节起点、长度、擦除及编程单位和是否分 Bank。这里只读静态计划 |
| `ss_driver_flash_data_read` | `flash_data_read` | 按四字节对齐读取数据区。控制器忙时拒绝 |
| `ss_driver_flash_erase_start` | `flash_erase_start` | 输入一个完整擦除单元的绝对首址 |
| `ss_driver_flash_program_start` | `flash_program_start` | 输入一个对齐编程单元。字数依次为 1、1、2、8，F103 为低半字，高 16 位填零 |
| `ss_driver_flash_complete_try` | `flash_complete_try` | 在原线程领取，WOULD_BLOCK 时让出执行，下次继续。完成后再次领取返回 STALE |

所有 C 输出与编程数组均为调用栈上的对齐对象。驱动拷贝有限个字，对齐与授权由 SVC 检查。只有提交成功才进入领取，切勿把提交当成完成。一次至多一个在途操作。编程前检查擦除态，拒绝全 1 写入，读取全 1 无法证明外部软件未写过 ECC 位。只对本工程自行擦除并记录为未使用的单元编程。擦除后分段回读，每次至多 128 字节。编程后按一整个编程单位回读。相等才报告成功。

超时、控制器错误、回读不一致或未领取时所有者退出会隔离该区域。若硬件仍忙，节拍服务继续检查并在静止后尝试重新锁定。没有回滚保证。掉电恢复、残缺记录选择、磨损均衡、备份以及 ECC 严重故障后的现场处置由集成方设计。不要对未知页直接试写。

## 可复核结果

[首轮构建](../tests/engineering/iflash-build.json) 后按 G4 CR 复位值和 F1 HSI 前置条件扩展了模型，发现并修复 G4 普通编程锁状态识别和 F1 缺失的时钟检查。[修复后构建](../tests/engineering/iflash-recheck.json) 对应四系列七个 C/Rust ARM 制品、19 个配置拒绝、7 处分区表变异。[寄存器模型](../platform/stm32/src/iflash/tests.rs) 不模拟存储单元磨损、电源及真实时间。后续上板仅可使用逐板确认的空闲测试分区，按擦除、空白核查、编程、回读、复位重读顺序检查并复核固件区完整性。
