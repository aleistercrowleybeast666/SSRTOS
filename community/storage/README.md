# 在存储所有者中接入 FatFs 与 littlefs

这是两个可选的文件系统适配器。默认应用和内核不编译本目录。用户提供上游源文件。[具名 SD 卡工程](../../docs/STORAGE.md#从本地-fatfs-新建-sd-卡工程)另提供 FatFs R0.12c 磁盘接口，使用原生卡驱动并禁用格式化。下文的格式化仅发生在 RAM 模型中。生成器不接触探针、物理磁盘或外置 Flash。

## 新建 Protected 工程

使用 [双实例 RAM 工程](../../docs/STORAGE.md#可选文件系统的-ram-验证)。生成器将本目录的历史 `ss_media.h` 作为 `ss_fs_media.h` 引入，相应保护宏改为 `__SS_FS_MEDIA_H`，同时更新引用方。这样能与 SDK 的原生块接口 `ss_media.h` 同时使用。旧工程保留原来的文件名、哈希与验证记录。请勿把两个原名相同的头文件直接放入同一引用路径。

## 在工程中试用

在仓库根目录使用配置好的 SSRTOS 开发环境。需有 `gcc`、Arm GNU 工具、Rust 和 QEMU。两个库可以分别提供。以下命令在一个新目录生成可供 SSStudio 打开的两个独立工程，并运行主机、ARM 构建、制品核查与仿真。

```powershell
$fat = Join-Path $HOME 'STM32Cube/Repository/STM32Cube_FW_H7_V1.12.1/Middlewares/Third_Party/FatFs/src'
$lfs = 'D:/Tools/sources/littlefs-v2.11.2'
python tests/host/media_backends.py --fatfs $fat --littlefs $lfs --integration --projects target/storage-lab
python tests/acceptance/demos_live.py --case media
```

生成的 `ram_fatfs`、`ram_littlefs` 目录必须尚不存在。省略 `--projects` 就只用临时目录。省略 `--integration` 只跑主机测试。最后一条命令独立重放已保存的 F407 采样和 QEMU 摘要，既不依赖上游库，也不执行新实验。

[输入清单与生成规则](../../tests/hardware/media_fixture.py)固定版本、文件字节及编译宏。换行转换也会改变摘要。需使用上游原始字节。FatFs 取自 STM32CubeH7 1.12.1 的 ChaN R0.12c，保留 `ff.c`、`ff.h`、`diskio.h` 的许可声明，配置使用[本地 512 字节扇区方案](../../tests/host/media/ffconf.h)。littlefs 取自 [v2.11.2](https://github.com/littlefs-project/littlefs/tree/adad0fbbcf5382c20978d07f94f9c13be9041c1b)，保留 BSD-3-Clause [许可和说明](https://github.com/littlefs-project/littlefs/blob/adad0fbbcf5382c20978d07f94f9c13be9041c1b/LICENSE.md)。上游字节不进入 SSRTOS 仓库，发布自己的源码或二进制时需复核相应许可。上游版本更新后需重新审查并重测。

## 接口与责任

1. 参照[服务指南](../../docs/SERVICE_GUIDE.md)在 `system.toml` 建立端口、身份和设备绑定。示例的 `backend = "Ram"` 描述底层介质。只有 recorder 线程挂载并管理卷。客户端按既有接口异步提交和取回。客户端不可指定路径、卷、身份或挂载点。
2. 向这个所有者工程显式加入 `ss_media.h`、`media_internal.h` 和对应的适配器、上游库及经过审查的块设备实现。单线程串行处理多个客户端，为每个服务链接设置一个独立且不重叠的 `SsMediaNamespace`。确需共享文件时单独批准。服务端权限和命名空间都要允许才能写。命名空间由所有者建立，应用配置不会自动证明它们互不重叠。
3. 每个物理卷只设一份 `SsMediaState`。FatFs 单卷为驱动器 0，使用短文件名，无动态长文件名缓存。littlefs 需设置已挂载的 `littlefs`、独立的 `file_cache` 及 `cache_bytes`。文件缓存不能与读、写及预读位图重叠。驱动、库和调用者统一启用 `LFS_NO_MALLOC`。库文件在各自编译单元使用相同配置，见生成工程的 `profile_*.c`。
4. 所有者线程循环调用 `ss_service_storage_serve_try(&server, ss_service_storage_fatfs, &space)` 或 `ss_service_storage_serve_try(&server, ss_service_storage_littlefs, &space)`。每个请求最多 32 字节。文件号加 `first` 后编码为四位十六进制数，使用 `/SS00XXXX.BIN`，最多 65536 个文件号。`limit` 限制单文件可访问范围。仅首块写可创建文件，禁止跨过文件末尾产生空洞。写入不截去旧文件尾部。
5. 读写量和关闭结果均须检查。遇到 I/O 或介质超时就锁住全卷，其他链接也无法继续访问。由所有者完成静止、卸载、介质恢复和一致性复核之后才能重新初始化。请求方超时无法撤销已发生的写入。重试前先确认持久状态。不要在挂载失败时自动格式化用户介质。

[主机测试](../../tests/host/media/native.c)覆盖 1024 字节分块读写、跨扇区、重新挂载、只读、空洞、越界、同步失败和另一链接的拒绝。板上测试用两个真实线程和 8 字节文件，在每次读取前重新挂载。每轮同时检查普通日志满丢弃、二进制和合成故障通道。两个参考介质都是 64 KiB 的 RAM，分别模拟 128 个 512 字节扇区、16 个 4096 字节 NOR 擦除块。

RAM 工况实板范围是 STM32F407VET6、HSI、Standard、无 MPU 的可信程序。外部驱动、上游代码、时间预算、复位后持久化和掉电安全须由采用方重新验证。此处未授予任何 Protected 特权。单个请求的字节数有界，文件系统的扫描、擦除、垃圾回收及底层介质忙等待仍需平台单独计时和限时。实测证据见 [media.json](../../tests/acceptance/validation/media.json)。

[H743 实体 NOR 试验](../../tests/hardware/README.md#h743-两扇区-littlefs)额外验证了 littlefs 与同一所有者回调在两块真实介质上的交互。只在隔离的台架镜像中使用固定文件和地址。普通模板不包含自动格式化或擦除功能。
