# Rust 遥测记录器

用一块 MCU 或 QEMU 演示采样、报文、文件和重读的完整路径。此例在 Standard 应用内使用 `smoltcp` 的 IPv4/UDP 报文处理与 `embedded-sdmmc` 的 FAT 卷管理。所有字节均停留在私有 RAM，无引脚配置。工程不启动 MAC、无线设备或实际 SD 卡。

## 运行

在 SDK 根目录执行以下命令。仿真成功应返回 `RESULT 0 FAULTS 0`。

```powershell
. .\scripts\env.ps1
ss new .\target\MyRecorder telemetry
ss build .\target\MyRecorder
ss verify .\target\MyRecorder
ss test .\target\MyRecorder
ss verify .\target\MyRecorder --simulation
```

也可从 SSStudio 新建工程，选择“UDP 遥测与 FAT 记录”。应用使用两份配置，库由 `system.toml` 的 `libraries = ["fat", "udp"]` 选入。首次构建需准备 Cargo.lock 中的依赖。

## 程序路径

1. 单个 Rust 线程在自己的栈中创建固定容量块设备。写入分区表、引导扇区和两份 FAT 首扇区。目录和文件按需占用其余页面。
2. 生成 40 条 32 字节的记录。前 4 字节是 `LOG1`，接着是小端的 32 位序号、系统 tick 和十个 16 位模拟读数。每次处理后睡眠两个节拍，采样间距还包含处理时间。
3. 发送端和接收端在内存内交换 60 字节 IPv4/UDP 数据报。先修改一个负载位，要求接收端拒收。还原原始报文后再核对负载并追加至 `TELEM.BIN`。校验和只用于传输错误检测。
4. 写满 1,280 字节后，再追加一个字节应返回 `Limit`。释放卷管理器，重新打开同一块设备，逐条核对文件，检查 EOF 和越界读取。
5. 仿真版检查一批数据后退出。普通版每批完成后休眠 500 tick，再从一块新内存盘开始，累计成功批数、记录数、追加字节和重挂载读扇区数。首次失败的编号保留在 `TELEMETRY_REPORT` 第 2 个字中，1 至 7 依次对应介质、报文、完整性、存储、内容、限制和休眠错误。

## 限制

[RamDisk](../../service/extensions/src/fat/ram.rs) 的 FAT16 分区为 8,192 个 512 B 逻辑扇区，另有一个分区表扇区。此例只分配 8 个可写页，文件系统显示的逻辑空闲容量不能作为实际写入预算。四页用于初始化，一页目录，三页文件。未分配区域读为零，已用页面不回收。写入前检查单次块请求的全部空间，无法回滚多调用文件事务。禁止依此推断断电可靠性。

应用预留 32 KiB RAM，包含 30 KiB 线程栈。示例仅证明给定用例完成，未证明任意输入下的栈上界。重新挂载通过 `ReadOnly` 适配器，每轮最多请求 1024 个逻辑扇区。[只读卡示例](../sd_fat)将同一适配器接到 SDMMC1。真实介质的写入需要另行提供块设备、可信时间源和掉电恢复。固定地址和端口不验证通信对端身份。第三方服务尚未获准用于正式 Protected。
