# 晚间实物对端检查

**当前仅软件已验证，所有新外接实验均为 UNKNOWN。** 没有连接外部总线、打开 COM 端口或向卡和外置 Flash 写入。分组测试，不把任意退役控制板默认当作无负载实验板。确认电源、共地、SWD、引脚及对端协议，断开电机、功率输出和其他总线节点。原程序必须允许被覆盖。未接入时不要执行烧录命令。

## 接线草案与验收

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
