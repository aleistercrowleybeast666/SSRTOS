# Alpha.1 源码与复核范围

[验收矩阵](acceptance/MATRIX.md) · [分项覆盖](acceptance/QUALITY.md) · [存储设计](STORAGE.md) · [历史 P0 复杂度](acceptance/COMPLEXITY.md)

## 本次结论

D08 仍为 UNKNOWN。Alpha 提供工程自检、失败记录和未审清单。没有独立人员签审、工具资格或完整 MC/DC。更换源码、编译参数、工具链或硬件假设时按影响复验。

| 输入 | 观察 | 保留限制 |
| --- | --- | --- |
| [当前清单](../tests/alpha/results/review.json) | 196 个源码文件、1,573 个函数、133 个超过 15、266 个手工复核点。内核 92 个函数，最高 14。 | 含宿主工具，不含生成文件、外部库和 GUI。汇编按文件另列。 |
| [147 个构建](../tests/alpha/results/screen.json) | 142 份三板固件与 5 份存储构建。31 个候选函数，769 组候选，412 组存在独立符号，共 414 个位置。 | 仅 ARM、STM32、驱动和 SDK 范围中超过 15 的函数。不能由符号推导运行次数。内联、泛型、链接裁剪和符号格式都影响结果。 |
| [主机覆盖](../tests/alpha/results/coverage.json) | C 工作线程 254/254 分支方向及 53/53 MC/DC 条件。路由 68/68 和 10/10。可写介质适配器两种配置均 21/21。 | 只读两种各 19/21。`SS_STORAGE_WRITABLE` 为编译常量，写后状态不可达。第 35 和 88 行未配对，保留缺口。 |
| [内核方向](../tests/acceptance/validation/coverage_kernel.json) | 核对冻结源码后复用 381/384，三处 Lean 条件不加覆盖分。 | 分支方向不能折算为 Rust MC/DC，更不能替代设备执行覆盖。 |
| [目标指令检查](../tests/alpha/results/objects.json) | 55 个 Protected 镜像、155 个应用、176 个线程。 | 特定指令、段和入口约束。机器码细化、物理时间上界留作研究。 |

P0 的 104 份镜像、27 个函数和旧版本复核工具保留在原修订。旧筛查在新源码首次运行时因 `arch/arm/apps.rs` 摘要变化被拒绝。Alpha [配置复核器](../tests/alpha/screen.py)重新核对 ELF 和命令摘要，对应用另查子 ELF、BIN 摘要和镜像嵌入。Rust 按已识别的 cfg 条件重解析，保留宏和常量路径。C 的 `Media_Locate` 在 SD 配置仍保守保留 QSPI 条件。双介质里 `Service::call` 和 `Media_Locate` 分别有两处匹配，分支分母不按符号数量倍增。配置检查通过 18 个拒绝反例。

## 存储可信边界的复核入口

1. [SVC 155](../arch/arm/driver/media.rs#L78) 由当前线程确定应用，校验设备类型、标志、对应大小、运行中栈范围及异常帧上界。发起编程和轮询读取分别处理。两个 unsafe 点仅在校验后的调用期读取或复制 32/512 字节。检查 MPU、ABI、浮点堆栈、内核缓冲区与用户栈不重叠及切换时机。单实例分发估算 15，双介质 18，源码并集 19。
2. [设备事务](../driver/src/media.rs#L137) 先授权，再按令牌和控制器状态推进。超时、撤销、复用和离线需要逐项复核。无法确证中止时锁存隔离，不得简单清标志。该路径只允许 PIO，不能把结论外推到 DMA。双槽中的任一路清理失败也必须尝试另一条。
3. [SD](../platform/stm32/src/sd.rs) 与 [NOR](../platform/stm32/src/nor.rs) 要区分主机停止、命令完成、介质已写入及断电可恢复。实卡尚未接入。NOR 的读回不覆盖 Protected 编程和擦除，保留 UNKNOWN。
4. [静态配置](../tools/config/src/storage.rs)、[介质适配](../sdk/c/src/ss_media.c) 与 [消息路由](../sdk/c/src/ss_store.c) 共同约束所有者、分区范围、定长消息和接收方。对照负例检查文件范围溢出、写权限、排队、取消后晚到、代数失效、统计饱和与饥饿风险。固定优先级下低优先级服务时间由集成配置约束。

## 重放

使用 [Alpha 测试说明](../tests/alpha/README.md) 的工具环境。以下命令只做主机检查，不操作板卡。

```powershell
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets -- -D warnings
python scripts/dependencies.py --check
python tests/acceptance/coverage_c.py --check
python tests/acceptance/source_inventory.py
python tests/alpha/screen.py
python tests/host/config_screen.py
python tests/acceptance/host_evidence.py --current
```

以上配置已执行通过。`screen.py --images target/alpha` 需要原构建目录，重新运行 nm 并比较，缺少目录时使用保存数据和当前语法树复核。完整重建路径改变时命令摘要允许发生变化，但必须形成新记录和差异审查。首次新增介质替身测试用 UINT32_MAX 同时作为状态值和“未注入”哨兵，未按预期注入。改用独立使能位后四种适配器配置通过，未改生产实现。
