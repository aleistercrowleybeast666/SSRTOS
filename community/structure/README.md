# 按端口和驱动包组织工程

这两个 MIT 示例演示普通开发者可独立交付的内容。应用和驱动都在应用侧运行，未增加内核接口。目录本身无需出现在模板列表中。

- `logger.toml` 是供集成者追加到 `components/system.toml` 的示例片段。`logger.c` 只读自己的 `reading` 输入。将其保存到 `apps/logger/main.c`，保留原采样和滤波应用。
- `counter/` 是完整的只读计时器驱动包。复制到 `protected_device` 工程的 `drivers/counter/`，用 `ss driver add` 注册给已获授权的 `heartbeat`，在该应用调用 `Counter_TryRead`。监督应用只读取心跳端口，不需要计时器权限。

在完整 SDK 根目录用 `python scripts/prepare-structure.py D:\Projects\MapExamples --verify` 自动完成上述组装，并运行目标制品复核和 QEMU 测试。输出目录必须是新目录。默认嵌入 SDK，使用开发树时也可加 `--shared`。去掉 `--verify` 只做生成和配置检查。控制器、端点与预算的说明见[工程指南](../../docs/PROJECT_START.md)。
