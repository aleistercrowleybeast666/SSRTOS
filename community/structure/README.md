# 按端口和驱动包组织工程

这些 MIT 示例演示普通开发者可独立交付的内容。应用和驱动都在应用侧运行，未增加内核接口。目录本身无需出现在模板列表中。

- `logger.toml` 是供集成者追加到 `components/system.toml` 的示例片段。`logger.c` 只读自己的 `reading` 输入。将其保存到 `apps/logger/main.c`，保留原采样和滤波应用。
- `pair.toml`、`meter.c` 和 `client.c` 是 F407VE 双应用工程的配置和两份源码。`meter` 独立承载驱动，只读 TIM2 端点 0，向本地 `sample` 发送计数值。`client` 没有设备权限，通过本地 `reading` 接收。应用之间没有函数、头文件或对方的标识符依赖。仿真核对两次消息的顺序和代数，计数值不代表实板频率。
- `counter/` 是两份 Protected 示例共用的只读计时器驱动包。复制到 `protected_device` 工程的 `drivers/counter/`，用 `ss driver add` 注册给已获授权的 `heartbeat`，在该应用调用 `Counter_TryRead`。监督应用只读取心跳端口，不需要计时器权限。

在完整 SDK 根目录用 `python scripts/prepare-structure.py D:\Projects\MapExamples --verify` 自动完成上述组装，并运行目标制品复核和 QEMU 测试。输出目录必须是新目录。默认嵌入 SDK，使用开发树时也可加 `--shared`。去掉 `--verify` 只做生成和配置检查。控制器、端点与预算的说明见[工程指南](../../docs/PROJECT_START.md)。
