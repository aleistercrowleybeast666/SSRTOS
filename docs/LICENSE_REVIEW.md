# MIT 授权与分发核对

SSRTOS 自研内核、端口、驱动、服务、SDK、CLI、SSStudio、VS Code 扩展、示例、验证工具、Lean 证明和文档采用 [MIT](../LICENSE)。署名经维护者确认，统一为 `Copyright (c) 2026 SSRTOS Contributors`。[OSI 标准正文](https://opensource.org/license/mit)不附加商业、修改或开源限制。副本和实质部分须保留版权及许可声明。业务代码可自行选择许可。第三方文件、设备数据和用户提供的组件均保留各自条款。

MIT 允许修改。原版验证只适用于可复核的版本、配置、制品、工具链和测试条件。改变实现后需要重新分析影响，原版结论不会随许可证转移。本地候选等待维护者决定是否发布，此流程不增加 MIT 条件。

## 内容与复核方法

| 内容 | 来源与处理 |
| --- | --- |
| MAX6675、TMP102 | 原版元数据为 `NOASSERTION`。两个目录及三个专用测试的原始文件共 17 个，按[路径与摘要](withheld.json)留档，未纳入当前源码树和分发物。原始修订及其历史包含这些内容，勿直接公开历史。原模板入口 `examples/driver` 现为独立编写的 [SPI 回环](../examples/driver/README.md)，不承接原传感器的实测结论。 |
| 图形和样本 | [图标生成脚本](../scripts/write-icon.ps1)绘制 SSStudio 标识，官网使用同形矢量图，界面截图来自本项目。IOC 及 SVD 是测试输入，未分发芯片厂完整库、实际板图、探针编号或个人工作目录。不得将用户导入的文件作为自研内容随包发布。 |
| Rust | 63 份锁定 crate 对照原包校验和及 120 个声明文件，Rust 工具链另附 13 个声明。按[上游说明](https://rust-lang.org/policies/licenses/)复核实际链接的运行时。保留 void 1.0.2 的固定上游 MIT 文本与 unicode-ident 的 Unicode 声明。保留第三方 Apache-2.0 文本。 |
| Windows 和扩展 | 逐字节对照 [WebView2 SDK 1.0.3537.50](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3537.50) 的三项二进制、LICENSE 与 NOTICE。保留原声明、免责和非背书条款。VSIX 包含自研 MIT 与 [esbuild 0.25.12 原声明](licenses/esbuild-0.25.12/LICENSE)。不携带浏览器运行时和 IDE。 |
| 构建工具与外部代码 | [第三方清单](DEPENDENCIES.md)列出 npm、可选 ESP 工具、语法分析等构建依赖。它们不随 SDK 安装。仅分发[存储适配器](../community/storage/README.md)，不分发 FatFs、littlefs、Cube 库、用户板级工程或上游固件。 |

## 重放

```powershell
python scripts/alpha_rights.py
python scripts/alpha_rights.py --tools $env:SS_TOOLS
python tests/host/kit.py
```

第一条交叉检查[留档清单](../tests/engineering/rights.json)、工作区元数据和原始声明。第二条需维护者构建环境，对照缓存原包。第三条用合成负例检查遗漏、替换与夹带。分发脚本还要扫描解包内容及 VSIX。新增依赖或更换声明时须先核对上游并重新生成清单。历史 [Apache 候选核对](../tests/alpha/results/rights.json)只描述原修订。

[英文声明索引](../THIRD_PARTY.md)随工程和安装包携带。`--require-public` 检查发布批准状态，未经批准返回非零。文件摘要用于验证完整性，不证明权属、发布人身份或法律合规。
