# 在 STM32F103C8T6 上采集内部参考

用没有外部接线的 C 示例检查 ADC1 通道 17。使用 8 MHz HSI、64 KiB Flash、20 KiB SRAM 和 Standard。项目只授予读通道 17 的权限，保持所有 GPIO 在默认状态。无 MPU，系统调用检查不能阻止程序直接访问寄存器。

在 SDK 根目录运行以下命令。

```powershell
. .\scripts\env.ps1
ss build examples/f103_adc
ss verify examples/f103_adc
ss flash examples/f103_adc
```

最后一条是预演。QEMU 的 netduino2 只覆盖 Cortex-M3 处理器路径，`ss test examples/f103_adc` 应提示 SS512。测试 CPU 抢占可运行 `ss test tests/simulation/f103`。

程序先验证未授权的通道 16 被拒绝，同时检查输出变量不变。丢弃通道 17 的首个样本，随后每次取样后睡眠 5 个节拍。每 16 个样本更新一次文件内的 `s_report`。用调试器暂停后查看窗口数、四舍五入均值、极值和错误数。样本为 12 位原始码。时钟、供电和参考源均未校准，不能直接从均值推断供电精度。发生读取错误时停止发布并休眠，启动校准失败时应用不会启动。

详细寄存器路径和验收方法见 [F103 平台](../../docs/F103.md)。
