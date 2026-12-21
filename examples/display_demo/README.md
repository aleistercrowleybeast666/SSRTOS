# F407 低亮度显示一次后休眠

适用接线为 STM32F407VET6、PB10/SCL、PB11/SDA、地址 `0x3C`、SSD1306 兼容的 128 × 64 I²C 模块。核对上拉、电压和独占总线后再烧录。此工程每次复位会短暂点亮一次。其他尺寸、控制器、引脚或要求持续黑屏的场合请用[仅关屏台架](../../tests/hardware/README.md)或保持断电。

```powershell
ss new target/panel/display_demo display_demo
ss build target/panel/display_demo
ss verify target/panel/display_demo
```

SSStudio 中选择此模板，检查 Hardware 中的 `display` 绑定、Applications 的写权限与 Code 中的实际源文件，构建与独立核查后再使用 Debug。按[台架流程](../../tests/hardware/README.md)核实 CMSIS-DAP 序列号、型号与内部 Flash 前 128 KiB 可用。用 `ss observe` 时在上电后预留至少 2 秒，保持项目名 `display_demo`，加 `--seconds 1.16 --halt-check`。不要在显示期间停止 CPU。

`panel` 是 Standard 的独立 MPU 应用，只获该地址的写权限。[显示驱动](ssd1306.c)在调用者上下文按页写入 1,024 字节，仅 10 列非零，内容为小字母图案 `SS`。先以 `AE` 关闭显示，`81 01` 设低对比度，数据传输全部成功后才发送 `AF`。等待 160 tick，连发两次 `AE`，最多三组。任何准备错误都会转到关屏路径。总线失效、永久掉线或 CPU 停顿不能保证屏幕熄灭。命令参考 [SSD1306 控制器手册第 9 至 10 节](https://www.olimex.com/Products/Modules/LCD/MOD-OLED-128x64/resources/SSD1306.pdf#page=30)。

[实板结果](../../tests/acceptance/validation/display_demo.json)记录 1,060 次成功传输、160 tick 的开启间隔和关屏成功。驱动等待 STOP 后的总线空闲并核查晚到错误。读数未测外部光学亮度，也未确认字形。可用 `python tests/acceptance/demos_live.py --case display_demo` 重放。主机[传输替身](../../tests/host/display.c)覆盖每个位置单次无应答、整屏掉线和等待失败。
