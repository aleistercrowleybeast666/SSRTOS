# 独立工程、共享 SDK 与离线构建

SSStudio 和 VS Code 调用同一个 `ss`。Windows 开发包的根目录包含 SDK 源码、模板、平台描述、`project-sdk.json`、本地 Cargo 依赖和工具。创建工程默认复制运行所需的 SDK 子集。开发者仍需安装与目标兼容的编译器、汇编器和链接工具。仅在选用相应功能时才需要 Lean、QEMU、Python 或硬件工具。

## 新建和迁移

```powershell
ss new "D:\Projects\温度 记录" minimal --mcu STM32F407VET6
Set-Location "D:\Projects\温度 记录"
.\ss.cmd sdk status
.\ss.cmd generate
.\ss.cmd build
.\ss.cmd verify
.\ss.cmd test
.\ss.cmd verify --simulation
.\ss.cmd flash
```

最后一条只生成烧录计划。选中真实外设、PLL 或平台不提供 CPU 代理时，仿真可能不可用。现有板卡实验只适用于当时的具体镜像和台架。新工程中应另行核实 PCB 接线、介质权限、调试目标和实际时钟。

| 文件 | 作用 |
| --- | --- |
| hardware.toml、system.toml | 工程主配置。模式只由 system.toml 中的 Standard 或 Protected 决定 |
| apps、drivers、include、tests、模板应用源码 | 开发者维护，SDK 切换不替换这些文件 |
| cubemx | 仅作参考，见[显式厂商组件](STM32_VENDOR.md) |
| ssrtos/ | 可读可改的 SDK 源码、构建与验证工具、平台插件、依赖、MIT 原文和第三方声明 |
| ssrtos.lock、ss.cmd | 固定的清单摘要和相对路径启动入口。校验摘要用于比较内容，来源仍需另外判断 |
| .ss/ioc | 增量导入基线，建议随工程保存 |
| .ss/build、.ss/generated、.ss/simulation | 本地派生制品。迁移后重新编译并验证 |
| .ss/sdk-history | 本地回退记录，不随默认 Git 提交迁移 |

提交时检查 `git status`。生成的 .gitattributes 为 SDK 和 IOC 基线保留字节。若应用有自己的授权，单独提供应用许可证。SSRTOS 的 MIT 适用于自研部分。第三方声明位于 ssrtos/THIRD_PARTY.md、ssrtos/docs/dependencies.json 和 ssrtos/notices。厂商代码及项目额外依赖按各自条款审查。

拷走整个工程后使用其中的 `ss.cmd`，无需原仓库或全局 SDK。支持由[本地 Cargo registry](https://doc.rust-lang.org/cargo/reference/source-replacement.html#local-registry-sources)锁定的外部库。用已安装的工具链离线重建 Rust 扩展时，可在 ssrtos 目录执行 `cargo build --frozen --release -p ss-extensions --all-features --target thumbv7em-none-eabihf`。若更换芯片，改用适用的编译目标。不要从未知来源运行工程内的脚本或二进制文件。

## 切换版本

```powershell
ss sdk list
ss sdk register "D:\SDKs\SSRTOS Next"
ss sdk status .\Demo
$change = (ss sdk upgrade .\Demo --from "D:\SDKs\SSRTOS Next" --json | ConvertFrom-Json).data
$change.comparison
$change.modified
# 确认输出且 can_apply 为 true 后才执行
ss sdk upgrade .\Demo --from "D:\SDKs\SSRTOS Next" --apply --review $change.review
$undo = (ss sdk rollback .\Demo --json | ConvertFrom-Json).data
ss sdk rollback .\Demo --apply --review $undo.review
```

* 升级和回退使用工程外已安装的 CLI，避免替换正在运行的可执行文件。命令先比对两个清单、配置修订和本地改动。只对已锁定的工程执行同布局切换。若有源码修改或新增文件，先在自己的分支保存并合并。工具拒绝直接覆盖改动。历史条目可用 `--entry` 指定。切换后使用新版本重建制品，重新核对影响。
* 想让多个项目共用同一份只读 SDK 时，新建加 `--shared-sdk`，或在当前开发环境显式设置 `SSRTOS_PROJECT_MODE=shared`。`--embed-sdk` 可显式选择独立模式。共享工程不复制工具或源文件，在目标电脑注册相同版本的 SDK，并使用匹配版本的 CLI。`ss sdk remove <完整摘要>` 只撤销注册。注册信息默认放在用户本地应用目录，可指定绝对路径 `SSRTOS_HOME`。
* 未带清单的开发仓库可在本机以匹配的 CLI 和验证器创建私人快照，要求 Git、Python、已缓存的 Cargo.lock 依赖及 Rust 工具链许可材料。源码 SDK 压缩包可在离线构建工具后从随包的依赖创建快照。共享开发仓库显示 DEVELOPMENT，属于可变工作副本。历史未锁定工程显示 UNPINNED，仍可按原方式构建。
* 修改所用内核、平台或驱动后，`ss impact` 和 `ss verify` 会复算输入。旧制品过期，新的自定义制品须独立验证。修改编入主机 CLI 的生成器或芯片描述后，要重建主机工具并生成对应 SDK。合格的自定义镜像不会自动继承官方实板结论。Protected 仍执行 MPU、时限、权限、编译选项、Lean、影响分析和制品检查。

可复核 [测试代码](../tests/engineering/independent_sdk.py) 和[独立工程实验](../tests/engineering/independent-sdk.json)、[Git 换行及迁移复验](../tests/engineering/independent-sdk-git.json)。不同 SDK 升级用本地构造的修订验证，未发布第二个正式版本。
