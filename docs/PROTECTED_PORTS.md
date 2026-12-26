# STM32 的四档起步能力

先选具体料号，再检查工程。四档只用于选择模板，运行模式仍由 `system.toml` 中的 Standard 或 Protected 决定。[当前数量与逐系列明细](STM32_SUPPORT.md)由已构建的 CLI 生成。[完整分组](stm32-support.json)位于 `stm32_modes.classes`。CubeMX 的小写 `x` 表示订货号中的等级占位，不能替换封装、密度或尾缀。目录排除 STM32MP 的 Cortex-A 产品和未知型号。

| 选择器 | CLI 筛选值 | 含义 |
|---|---|---|
| 无法搭载 | `unavailable` | 当前 Standard 最小模板也达不到静态下限。列出原因，保留将来移植的可能。 |
| 仅 Standard | `standard_only` | 有 Standard 起步配置。当前缺少受支持的 Protected 硬件绑定，或受 O0 镜像与 SRAM 布局限制。 |
| 可搭载 Protected | `protected_capable` | 两种模式均有起步配置。尚无对应料号的历史实板参照。 |
| 有 Protected 实板记录 | `protected_board_verified` | 两种模式均有起步配置，另有特定固件在该料号的计费回放。历史记录不能转移给新板、新工程或当前制品。 |

例如在已安装匹配 SDK、Rust 目标、ARM 编译器和 Lean 的开发环境中运行以下命令。查询内置型号不需要 CubeMX 数据库。若手工提供数据库、CMSIS 头或固件包，实际输入仍须和已审核的绑定一致。

```powershell
ss stm32 modes --filter G474 --json
ss stm32 modes --class protected_board_verified --json
ss assess --mcu STM32F446RET6 --json
ss new demo protected_app --mcu STM32F446RET6
ss assess demo --json
ss build demo
ss verify demo
```

在已有目录中也可检查 `ss assess board.ioc --json` 或 `ss assess . --json`。以 `classification.protected_template` 建议的模板为起点。原工程只改模式名不会生成隔离边界。独立工程须使用包含该移植的 SDK 快照。保留自有修改，按 SDK 升级流程更新，重跑验证。当前板 `current_board` 保持 UNKNOWN，直到单独取得该板证据。

## 两层平台能力

- 原生目标具有独立的控制器目录。由 `protected_scope`、应用权限、预算定时器占用、实际引脚和驱动契约共同决定哪些外设可用。原生 C071、G071 在 Protected 下只开放下一条所列范围。
- `reset_cpu_mpu_compare` 仅提供复位时钟下的单核 CPU、特权切换、静态 MPU、预算比较器及内核服务。沿用 CubeMX 的 `cubemx_standard` 历史标识字段，选模看 `classification`。只允许 IOC 引脚参考和导入基线，禁止设备绑定、时钟重配、外部驱动、重映射、外部 RAM 和缓存。TIM2 或 TIM5 由系统独占。通用 HAL/LL 走 Standard。
- `no_reviewed_binding` 等原因表示当前移植没有可用组合。F1 缺少已审核的 MPU 与 32 位计时组合。STM32F103C8T6 优先用 Standard。软件定时器或可被应用阻塞的轮询不能替代独立比较中断。N6 的 RAM 引导与 M55 入口、双核的另一核心所有权都须单独审阅。
- 所有 Protected 工程保留静态资源、权限、故障恢复、MPU、时间保护、O0、禁 LTO、Lean、影响分析与最终制品核查。检查实际 RAM、异常栈、应用栈、截止期、阻塞与预算。启动时钟和比较器读回不符时停止启动。禁止默默降级。模板可用不保证项目容量或硬件时限。

## 平台检查与依据

1. [目标生成器](../scripts/stm32_compare.py)用本机 CubeMX 索引、ST 官方设备头及固件包核对处理器、FPU、向量上限、定时器地址和位宽、RCC 门控、复位与调试冻结位。[内置表](../tools/config/src/chip/reset/parts.rs)记录目录与设备头摘要。原生变体另由 [variants.py](../tools/stm32/variants.py) 复核。外部源文件不随本项目重新分发。
2. Cortex-M0+ 仅限选定的 PMSAv6 器件。每个线程栈至少 512 字节且为 256 的倍数，低端完整 256 字节禁止非特权访问，扣除保护区后还要给现场和调用链留空间。遵照 [ST PM0223](https://www.st.com/resource/en/programming_manual/dm00104451.pdf) 的 MPU 限制。仅有 HardFault 时不合成状态寄存器、故障地址或 PC。
3. M3/M4/M7 按实装的指令集与浮点 ABI 选择工具链和 MPU 属性。低速复位时钟下，起步模板用较粗的 tick。L1 的 MSI 配置可查 [RM0038](https://www.st.com/resource/en/reference_manual/cd00240193-stm32l100xx-stm32l151xx-stm32l152xx-and-stm32l162xx-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf)。WB 的无线核心需保持未启动，参照 [RM0434](https://www.st.com/resource/en/reference_manual/rm0434-stm32wb-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)。
4. M33 只支持单域启动。按 [Arm PMSAv8](https://arm-software.github.io/CMSIS_6/main/Core/group__mpu8__functions.html) 分割栈两侧的可写区域并检查 RBAR、RLAR 和 MAIR。带安全扩展的适配只读检查当前选项，不能自动切换安全状态。保留配置或厂商启动代码的工程须先检查平台假设。
5. [主机制品检查](../tests/engineering/protected_ports.py)只对实际生成的镜像计数。相同分组只共享列明的属性。QEMU 使用代理 CPU、地址重定位与软件时间。M0+ 在 M3 代理上执行 Thumb-1，不能据此确认 M0+ 总线行为。Lean 结果限现有模型和配置。三种证据均不代替真实外设和物理时间验证。

## 小容量 Protected

[四个小容量镜像的布局检查](../tests/engineering/compact-protected.json)逐份重读 ELF 的栈界限并核对配置证书。C071 和 F373 的 24 KiB 版本保留 20 KiB 内核空间与 4 KiB 应用区。G411 的 22 KiB 连续窗口保留 20 KiB 和 2 KiB。三者内核空间均包括 16 KiB 异常栈和至少 4 KiB 内核数据区。更大的应用如无法满足分区、栈、时限或实际链接检查，构建仍会拒绝。其他目标保持原 24 KiB 内核预留。

| 起步配置 | 已编程 Flash 字节 | 已用或预留 RAM 字节 | 单线程栈字节 | 减去保护和最大现场后的字节 |
|---|---:|---:|---:|---:|
| C071C8 / C071RB | 55,322 | 21,480 | 2,048 | 1,720 |
| G411C8 | 56,622 | 19,432 | 1,536 | 1,296 |
| F373CB | 56,554 | 21,480 | 2,048 | 1,808 |

这些值绑定表中镜像。最右列为对用户代码的条件约束，实测栈水位仍为 UNKNOWN。参见 [ST C071 数据手册](https://www.st.com/resource/en/datasheet/stm32c071kb.pdf) 与 [G4 参考手册](https://www.st.com/resource/en/reference_manual/dm00355726.pdf)。

## 更换开发板时

历史实板依据为 [B3](../tests/acceptance/checkpoints/B3.json) 的三个指定镜像。F407VE、H743ZI 按原配置追溯。G474 实物为 RET6，当时固件按 RCT6 限容，不能把它计入 RCT6 实板或 RE 全容量验证。新 G474 重新确认丝印、容量、供电、接线、允许写入范围与探针绑定，设备标识只保存在本地。先用匹配的无外设起步镜像，再按实测时钟、启动诊断、应用抢占和实际故障恢复记录独立证据。不要沿用旧板绑定或无线升级流程。
