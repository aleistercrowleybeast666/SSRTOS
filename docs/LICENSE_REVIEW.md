# Alpha 分发核查表

**当前决定为 HOLD，仅供本地评估。** 自研部分预定采用 Apache-2.0。[候选原文](licenses/Apache-2.0/LICENSE)与 [Apache 官方文本](https://www.apache.org/licenses/LICENSE-2.0.txt)的字节一致。本地方案尚未获权利人最终确认，仓库未设根许可证。不要从仓库可见性、提交人、Git 邮箱或样例著作权行推断授权。[GitHub 对未授权仓库的说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)适用于阅读此处的分发限制。

## 内容与边界

|范围|当前核对|发布前操作|
|---|---|---|
|内核、官方端口、驱动、工具、文档和数据|仅拟用 Apache-2.0。没有推定权利人、年份或第三方专利授权|核实各贡献来源和权属，批准并加入根 LICENSE，处理必要的上游声明和 NOTICE，统一 README、包元数据与扩展声明|
|MAX6675 和 TMP102|[示例清单](../examples/driver/driver.toml)、[工程](../examples/driver/system.toml)和[社区包](../community/tmp102/drivers/tmp102/driver.toml)声明 `NOASSERTION`|逐包确认授权、来源、版本和保留条件，或把不明确的内容连同依赖它的发布项目移出公开清单并复测|
|标识、截图、板级资料、配置样例与测试数据|识别仓库自带素材，发布包检查个人目录和非预期制品|确认标识、美术、截图、手册及试验资料的公开权限。确认没有用户工程、探针序列号、工具缓存或原始第三方包|
|Rust 构建图|63 个外部 crate 原包与 Cargo.lock 一致。核对 120 份声明，另附 Rust 标准库的 13 份声明。构建图含可选项目和工具|保留原声明，按实际链接图和[上游 Rust 许可说明](https://rust-lang.org/policies/licenses/)复查。`void` 1.0.2 的 MIT 文本从已固定的上游修订补入，`unicode-ident` 需保留 [Unicode 声明](https://spdx.org/licenses/Unicode-3.0.html)和所选许可|
|Windows 桌面与 VSIX|对照 [WebView2 1.0.3537.50 原包](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3537.50)核对 x64 Loader、Core、WinForms、LICENSE 和 NOTICE。保留 SDK 声明、免责和非背书条款。扩展和源码均含 [esbuild 0.25.12 声明](licenses/esbuild-0.25.12/LICENSE)|不要随包重分发 WebView2 Runtime、VS Code 或工具缓存。改编译工具或随包组件后需重验|
|开发与复核工具|锁定 33 个 npm 项、17 个可选 ESP 工具依赖和 3 个语法分析包。未打包这些解释器、包管理器、依赖目录、编译器或调试器|按[第三方清单](DEPENDENCIES.md)单独准备。核对 npm 锁文件和打包助手声明，不表示逐个复核所有平台的二进制|
|可选文件系统、芯片库和用户应用|只提供适配和输入摘要，FatFs 与 littlefs 的上游源、用户库及据此生成的固件均不分发|使用者按[接入说明](../community/storage/README.md)核对其来源与声明。固件链接不同组件时重新分析|

## 复核

```powershell
python scripts/alpha_rights.py
python scripts/alpha_rights.py --tools $env:SS_TOOLS
python scripts/alpha_rights.py --require-public
```

首条在源码或解包 SDK 内核对[留档清单](../tests/alpha/results/rights.json)。第二条在已有构建环境重新比较依赖缓存、声明和桌面文件。第三条在未完成分发核查时应返回非零。完整打包另检查 ZIP 成员、VSIX 中的声明及禁止携带的上游文件。工具会拒绝意外的许可变更。权利人确认后需要用新结论、对应文件和复核记录替换这份候选清单，并重新检查所有分发包。上述机械检查不提供法律意见，也不代替公开发布批准。
