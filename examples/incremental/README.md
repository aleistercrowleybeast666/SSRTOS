# 单应用变化与集成复查

三个独立分区使用同一主帧。C 的 source 产生模拟值，Rust 的 filter 读取受控的 State，C 的 clock 只读取本地时间。硬件配置无外部引脚。所有时限均为算术演示的假设值，不能用作实板运行上界。

在 SDK 根目录执行 `ss build examples/incremental --protected-dev`。打开 `.ss/protected-dev/report.md` 与同目录的 impact.json、partitions.json。

在一份副本中只把 tuning.h 的 STEP 从 3u 改为 7u。先运行 `ss impact <副本目录>`，再构建并查询。预期 source 的依赖指纹和机器码改变，filter 的输入假设需要复核，clock 没有发现这条依赖。运行 `python tests/host/incremental.py` 会自动建立独立副本、比较前后 ELF 和 BIN、核对所有分区并测试破损证据和不合规选项。无需手动修改 SDK 中的示例。

所有结果保留 PROTECTED_DEV_UNVERIFIED。已知假设见 [验证说明](../../docs/VERIFICATION.md)。
