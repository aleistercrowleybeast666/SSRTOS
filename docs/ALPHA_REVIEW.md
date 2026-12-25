# Alpha.1 源码与复核范围

[验收矩阵](acceptance/MATRIX.md) · [分项覆盖](acceptance/QUALITY.md) · [存储设计](STORAGE.md) · [历史 P0 复杂度](acceptance/COMPLEXITY.md)

## 本次结论

D08 仍为 UNKNOWN。Alpha 提供工程自检、失败记录和未审清单。没有独立人员签审、工具资格或完整 MC/DC。更换源码、编译参数、工具链或硬件假设时按影响复验。

| 输入 | 观察 | 保留限制 |
| --- | --- | --- |
| [当前清单](../tests/alpha/results/review.json) | 193 个源码文件及 3 个分析脚本、1,575 个函数、133 个超过 15、266 个手工复核点。内核 92 个函数，最高 14。 | 含宿主工具，不含生成文件、外部库和 GUI。汇编按文件另列。 |
| [147 个构建](../tests/alpha/results/screen.json) | 142 份三板固件与 5 份存储构建。31 个候选函数，769 组候选，412 组存在独立符号，共 414 个位置。 | 仅 ARM、STM32、驱动和 SDK 范围中超过 15 的函数。不能由符号推导运行次数。内联、泛型、链接裁剪和符号格式都影响结果。 |
| [主机覆盖](../tests/alpha/results/coverage.json) | C 工作线程 254/254 分支方向及 53/53 MC/DC 条件。路由 68/68 和 10/10。可写 SDIO 与 SDMMC1 各 127/127 分支、23/23 条件，QUADSPI 123/123、21/21。 | 只读卡各 98/105、20/23，NOR 95/101、19/21。第 35、88 行以及 SD 轮询第 181 行缺少可独立改变结果的组合，未计入覆盖。 |
| [内核方向](../tests/acceptance/validation/coverage_kernel.json) | 核对冻结源码后复用 381/384，三处 Lean 条件不加覆盖分。 | 分支方向不能折算为 Rust MC/DC，更不能替代设备执行覆盖。 |
| [目标指令检查](../tests/alpha/results/objects.json)与[变化镜像复核](../tests/alpha/REBUILD31.md) | 55 个 Protected 镜像、155 个应用、176 个线程。 | 特定指令、段和入口约束。机器码细化、物理时间上界留作研究。 |

P0 的 104 份镜像、27 个函数和旧版本复核工具保留在原修订。旧筛查在新源码首次运行时因 `arch/arm/apps.rs` 摘要变化被拒绝。Alpha [配置复核器](../tests/alpha/screen.py)重新核对 ELF 和命令摘要，对应用另查子 ELF、BIN 摘要和镜像嵌入。Rust 按已识别的 cfg 条件重解析，保留宏和常量路径。C 的 `Media_Locate` 在 SD 配置仍保守保留 QSPI 条件。双介质里 `Service::call` 和 `Media_Locate` 分别有两处匹配，分支分母不按符号数量倍增。配置检查通过 18 个拒绝反例。

## 存储可信边界的复核入口

1. [SVC 155](../arch/arm/driver/media.rs#L78) 由当前线程确定应用，校验设备类型、标志、对应大小、运行中栈范围及异常帧上界。发起编程和轮询读取分别处理。两个 unsafe 点仅在校验后的调用期读取或复制 32/512 字节。检查 MPU、ABI、浮点堆栈、内核缓冲区与用户栈不重叠及切换时机。单实例分发估算 15，双介质 18，源码并集 19。
2. [设备事务](../driver/src/media.rs#L137) 先授权，再按令牌和控制器状态推进。超时、撤销、复用和离线需要逐项复核。无法确证中止时锁存隔离，不得简单清标志。该路径只允许 PIO，不能把结论外推到 DMA。双槽中的任一路清理失败也必须尝试另一条。
3. [SD](../platform/stm32/src/sd.rs) 与 [NOR](../platform/stm32/src/nor.rs) 要区分主机停止、命令完成、介质已写入及断电可恢复。[实卡记录](../tests/alpha/FIELD30.md)覆盖了两个控制器在特定扇区的写入恢复和 H743 双物理只读故障隔离。另有[单独的 NOR 试验](../tests/alpha/results/sector7.json)。上述配置没有同时改写两个介质，也没有验证所有中止时刻。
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

以上配置已执行通过。`screen.py --images <142 个工程的目录> --media-images <5 个介质工程的目录>` 使用[最新一轮差异构建](../tests/alpha/REBUILD31.md)及[物理介质的构建记录](../tests/alpha/results/media32.json)。这条命令需要原构建目录，重新运行 nm 并比较，缺少目录时使用保存数据和当前语法树复核。完整重建路径改变时命令摘要允许发生变化，但必须形成新记录和差异审查。首次新增介质替身测试用 UINT32_MAX 同时作为状态值和“未注入”哨兵，未按预期注入。改用独立使能位后通过。本轮按三种控制器分别重建只读和可写配置，17 组 C 插桩测试中有 11 组非介质统计逐项与上次一致。

## 工具来源和独立复核材料

[工具记录](../tests/alpha/results/origins.json)保留开发工具身份与归档成员的 SHA-256。[本轮比对](../tests/alpha/results/origins32.json)中 17 个开发工具有 15 个与此前快照逐字节一致，`ss` 和 `ss-verify` 是重新构建的调试程序。`python tests/alpha/origins.py --check-installed` 会严格核对这组开发工具，离线回放无需这些本机二进制。可分发候选的优化程序应以对应压缩包内 `manifest.json` 为准。对 6 份外部归档抽查 25 个实际使用的可执行文件、库和目标标准库。没有执行归档中的程序，未证明工具的正确性或全部依赖的来源。

| 归档 | 比对 | 限制 |
|---|---|---|
| [Arm GNU Toolchain 14.3.Rel1](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads) | i686 主机工具，7 个成员匹配[上游提供摘要](https://developer.arm.com/-/media/Files/downloads/gnu/14.3.rel1/binrel/arm-gnu-toolchain-14.3.rel1-mingw-w64-i686-arm-none-eabi.zip.sha256asc)对应的归档 | 首次用了同版本 x86-64 主机包，包本身摘要一致但所选工具与本机不匹配。根据实际 PE 类型改用 i686 后复验。两者生成目标均为 Arm |
| [Rust 1.90.0](https://static.rust-lang.org/dist/channel-rust-1.90.0.toml) | rustc、Cargo 和 thumbv7em-none-eabihf 标准库 3 个归档，6 个成员匹配 | 参照[发布通道说明](https://forge.rust-lang.org/infra/channel-layout.html)核对清单与摘要，未建立独立签名信任链 |
| [LLVM MinGW 20261215](https://github.com/mstorsjo/llvm-mingw/releases/tag/20261215) | 6 个成员与上游摘要对应的归档匹配 | 用于主机覆盖，不代表固件覆盖 |
| [Lean 4.19.0](https://github.com/leanprover/lean4/releases/tag/v4.19.0) | 6 个成员与下载的 Windows 包匹配 | 此次查到发布资源和长度，但没有可用的上游摘要。记录本地包摘要，来源强度较弱 |

```powershell
python tests/alpha/origins.py
python tests/alpha/origins.py --archives $archives --tools $env:SS_TOOLS
python tests/alpha/review_packet.py
python tests/alpha/review_packet.py --output target/independent-review
```

第一行重放记录。第二行需已构建的工具、匹配的安装与本地归档，文件名见 [origins.py](../tests/alpha/origins.py)。第三行在临时目录生成材料并逐项核对文件摘要。第四行写入新目录。复核人先检查 `forms.sha256` 和 `inputs.sha256`，保留原表，在副本记录人员身份和独立性、时间、结论、问题与复测依据。材料包括 133 个高复杂度函数、266 处 unsafe 或汇编相关位置、769 项配置投影和 21 道复核题。新增的 6 题分别核对屏幕写入边界、CAN 逐帧确认、实卡只读范围、CMD17 阶段、独立长测和静态 SRAM 对照。九项原待验范围都有可定位的复核题，见[试验索引](../tests/alpha/CLOSEOUT.md)。它们是复核输入，各行未填写代表待审核。工具链有变时重新生成，禁止沿用其他制品的结论。
