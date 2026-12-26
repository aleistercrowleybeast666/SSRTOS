# SSRTOS 静态站点

使用与验证工具相同的 Python 3.12 以上环境。只依赖标准库和仓库文件。输出是中英两套页面、自绘矢量图、样式、浏览器脚本、可下载的指南、JSON 和 CSV。无运行时服务、外部字体或浏览器遥测。中文是默认首页，英文入口在 `en/index.html`。

```powershell
python website/build.py --draft --out target/site
python website/check.py --site target/site
node website/check.cjs target/site
```

开发预览把当前 [STM32 选型](../docs/STM32_MODES.html)和历史验收分列。先用匹配版本的 CLI 跑 `python scripts/stm32_modes.py --check --cli target/release/ss.exe`。选型页支持按完整料号筛选，当前实板记录会链接到独立摘要。历史性能和原验收来自 `bad8383e`，两个 CSV 中的 Git 和 SDK 也属于该历史版本。快照中 `history.inputs` 保留原始摘要，顶层 `inputs` 记录生成预览时的实际文件。开发者可在完整 Git 克隆中运行 `python tests/engineering/replay_site.py` 复算[历史投影](../tests/engineering/site-history.json)，无需再上板。

`--draft` 只用于本地查看，生成时拒绝下载附件、发布事件或已批准发布的配置。公开版仍要求绑定可复核的同版制品及验收输入。

生成时使用不存在的目录。浏览器测试复用开发环境的 `playwright-core` 和本机 Edge，可用 `SS_BROWSER` 指定其他已装的 Chromium 通道。四种宽度、两种语言和两种主题共 96 组显示检查，并操作导航、过滤器、单位和深链接。可直接打开 `target/site/index.html`，或运行 `python -m http.server 8080 --bind 127.0.0.1 --directory target/site` 仅在本机浏览。

## 数据和版本

- [release.json](release.json) 是本轮候选版本和 SDK 的绑定。`0.1.0` 为组件版本，`v0.1.0-alpha.1` 为分发版本。验收表用 [scope.py](../tests/acceptance/scope.py) 对真实检查和历史映射求值。公开构建拒绝过期的矩阵或未复核的输入。开发中的 `--draft` 会显示提示并保留未知项，不能提供下载。
- [测量原始值](../tests/alpha/results/pll.json)复算分位数，另核对[当前构建等价性](../tests/alpha/results/pll-reuse.json)。八项实测取自[计量报告](../docs/acceptance/ALPHA_TIMING.md)。实时性图只比较同一指标。图表、数值和 CSV 均不表示物理上界。
- CSV 的 `mcu` 是镜像构建目标，`sample_mcu` 是实物。G474 样片为 RET6，保留历史 RCT6 配置。八项观察用各自原始计量镜像，`timing_sdk` 与站点当前 `firmware` 分开标识。
- 验收页的四板短测从[首次实验](../tests/alpha/results/four-fixtures.json)和[复验记录](../tests/alpha/results/field30.json)读取。生成和检查都会复放[端点比对](../tests/alpha/endpoints.py)，并对照完整快照和每个 CSV 字段。原始实验以各自 SDK 为准，不能整体外推到所有镜像。
- `data/snapshot.json` 带提交、SDK、原始文件摘要、采样时间、镜像摘要和历史映射。命名空间、板型、缓存或计量条件变化时更新说明和双语名称。`docs` 页直取双实例示例的时间窗和预算。随站提供部分 Markdown 便于查阅，完整相对链接应在相应 SDK 内打开。
- 默认构建不提供未发布的下载链接。本地 `--assets <候选包目录> --out <候选包目录>/site` 先逐包核对提交、版本、大小与摘要，再生成相邻文件的本机链接。不得上传本地站点或整套目录。

## 未来发布流程

当前为 HOLD，保留[权利与发布核查](../docs/LICENSE_REVIEW.md)。这里只提供配置，未创建项目、凭据、Git 标签、Release 或部署。以下由维护者在确认发布范围后实施。

1. 复核根 MIT 许可、第三方声明、权利检查脚本、发布状态和相应证据。批准的记录与 `release.json` 都必须落在要发布的同一提交。配置 [Cloudflare Pages Direct Upload](https://developers.cloudflare.com/pages/how-to/use-direct-upload-with-continuous-integration/) 项目 `ssrtos`，生产分支 `main`，预发布分支 `alpha`。不同项目名须同步更改工作流。
2. 在 GitHub 设置受保护环境 `ssrtos-pages` 和所需审批，配置该环境的 `CLOUDFLARE_ACCOUNT_ID` 与最小范围的 `CLOUDFLARE_API_TOKEN`。显式开启仓库变量 `SSRTOS_PAGES_ENABLED=true` 才可运行。密钥不得放入工作树、示例、站点或分发文件。
3. 从核对过的目标提交制作四个压缩包和 `release.json`、`SHA256SUMS.txt`，在草稿中备齐六个文件。维护者核对后才可公开。工作流只接收 [GitHub release.published 事件](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#release)，也覆盖从草稿发布的 Alpha 预发布。不会在 push 或 PR 时部署。
4. [工作流](../.github/workflows/website.yml)检查提交、精确版本、预发布标记和 [Release 资产](https://docs.github.com/en/rest/releases/assets)的 URL、大小、SHA-256。下载文件由本机和 CI 重新计算摘要，缺少摘要或依赖 latest 的链接均拒绝。只把生成的静态目录交给 [Wrangler Pages](https://developers.cloudflare.com/workers/wrangler/commands/pages/)。Zip 实物留在 Release。权限、分支策略、[响应头](https://developers.cloudflare.com/pages/configuration/headers/)及线上可用性需要届时复验。
