# SSRTOS 变更记录

## 未发布 · 2026-12-27

- 完成 [F4、G4、H7 起步镜像](docs/STM32_BINARIES.md) 579 项逐一比对和 81 个原生条目的 324 份带授权镜像复核。保留配置摘要与实物身份区别。离线选型支持筛选设备镜像与查看指定型号的测试记录。
- 五站另起 12 小时计时并完成工程复核。保留[中断记录](tests/engineering/port-interrupted.json)、原判据与[有线](tests/alpha/PORT_NIGHT.md)及[无线](tests/alpha/G474_APPLICATION.md)各自的观测限制。
- 修订 F407 分步访问台架的应用 Flash 槽，保持其余权限与布局限制。[两板短测](tests/alpha/PORT_DEVICES.md)核查定时器权限、DMA 恢复、片内分步访问和 ADC 窗口。未更改调度内核。
- 官网本地预览区分当前移植与原 Alpha 数据。历史验收和性能不自动转移到当前构建，暂未对外发布。

## 未发布 · 2026-12-26

- 统一通用 STM32 的 IOC 评估、预览和创建，纠正 F328、U5 及 H7R/S 的内存窗口，检查目标摘要、CMSIS 设备头、厂商实例和跨工程配置混用。
- 修正 H5 和 U3 的复位时钟，H72x/H73x 默认只使用固定 AXI 区域。修复独立源码包缺清单引起的 `SS640` 及解压后支持表的 CLI 定位。
- SSStudio 支持为通用 Standard 工程添加、预览和撤销 HAL/LL 直调。新工程不会自动启用 IOC 中的外设。
- [离线复核](docs/HANDOFF.md)按料号、配置、制品和实板分别记录。冻结基线和历史失败保留。

## v0.1.0-alpha.1 · 本地候选

首次公开预览的准备版本，基线 `e711c767f10d`。使用范围见[发布说明](docs/ALPHA_RELEASE.md)。组件版本保留 0.1.0，完整修订以包内清单为准。

### 新增

- Protected 可以静态配置多个软实时存储应用。每个控制器由一个应用独占，工作线程有自己的队列、缓冲、预算、权限和恢复策略。C 与 Rust 提供异步提交、取消、收集及服务推进接口。见[存储契约](docs/STORAGE.md)。
- [dual_storage](examples/dual_storage/README.md) 用内存介质演示数据与日志独立运行。提供裸块与可选 FatFs、littlefs 的集成方法。增加受限 SDIO、SDMMC1 和 QUADSPI 分步接口。
- SSStudio 可以编辑实例、路由、内存与 CPU 预算，物理介质配置会提示回复时限和写后核对。CLI、SSStudio 和 VS Code 扩展沿用 `hardware.toml` 与 `system.toml`。
- [H743 第 7 扇区实测](tests/alpha/README.md#b13h-写入擦除确认和重启隔离)覆盖 Protected 写入、清理、换代隔离和独立读回。保留未按期确认的两份配置。
- [三板性能及资源](docs/PERFORMANCE.md)、边界压力、带复位诊断的短测与[离线追踪](docs/acceptance/CURRENT.html)按构建身份关联。补充工程复核表、许可清单、分包脚本和[中英文静态站点](website/README.md)。
- [四板实验](tests/alpha/FIELD30.md)补充双 F407 外部 CAN、双向 UART、TF 单线读写恢复、H743 两个独立物理存储所有者，以及串口与板内 ADC 自检。
- [四站 12 小时运行](tests/alpha/NIGHT.md)分别给出结论。增加[实卡读命令撤销、邮箱和三板联测](tests/alpha/LINKS.md)，保留采集缺口、初次 OLED 超时和 C 烧录中断。15 份变化镜像完成实板重测。见[九项复核](tests/alpha/CLOSEOUT.md)。
- 监测工具支持按板卡实例选择同型号 MCU、分别记录启动原因和进度。采集器增加 CAN 计数关系与 SD 命令完整性检查。工程使用者可按[供应和余量分析](docs/acceptance/ALPHA_SUPPLY.md)复核成本假设。

### 兼容性与修复

- 现有 `[services.storage]` 单实例声明保留。迁移时改为 `[[services.storage_instances]]`，两种格式不能混用。沿用 Standard 和 Protected 两种模式。
- B13h 从历史禁止改为按条件验收。物理介质仍属 Experimental，声明原生存储后必须核对授权、隔离、撤销和故障恢复。没有可靠撤销证据时设备保持隔离。
- 双物理介质写入示例停止自动重试有歧义的卡写入。NOR 按文件检查整个记录槽为空，已满、部分完成或出错后停止写该路。旧工程不会自动更新。
- 源码包增加 `python scripts/build-cli.py`。在非 ASCII 路径下为 Windows GNU 主机链接器单独安排临时输出，补测不依赖预编译工具的独立开发流程。
- 修正文件系统头文件与物理介质头文件同名、模板计数和三板准备脚本沿用旧 SDK 的问题。保留不完整快照与原失败记录。

- 修正 F407 SDIO 读取溢出与写入启动顺序、H743 SDMMC1 单块读取的 FIFO 和完成判据。具名读卡服务使用有界轮询。按实际 APB1 分频支持 F407 CAN1 的 16 和 24 MHz 总线时钟。
- 区分 G474RET6 样片与历史 RCT6 构建配置。官网和导出表保留原计量条件。

### 未解决

[待验条件与使用限制](docs/KNOWN_ISSUES.md)包括通用组合事务、原生介质在途写入、H743 长测历史回退、F407 ADC 在线读取、时间假设、覆盖和独立复核。自研部分采用 [MIT](LICENSE)，[分发清单](docs/LICENSE_REVIEW.md)排除尚未明确授权的示例，公开发布待确认。
