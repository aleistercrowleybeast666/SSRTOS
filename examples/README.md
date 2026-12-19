# SSRTOS 示例工程

每个子目录都是独立工程。先在仓库根目录执行 `. .\scripts\env.ps1` 和 `cargo build --locked -p ss-cli`。`ss catalog` 输出供 Studio 与 VS Code 共用的模板列表。下列示例没有输出实际电机控制信号。

```powershell
ss new "D:\Projects\Learning SSRTOS\FirstPipeline" ipc
ss build "D:\Projects\Learning SSRTOS\FirstPipeline"
ss verify "D:\Projects\Learning SSRTOS\FirstPipeline"
ss test "D:\Projects\Learning SSRTOS\FirstPipeline"
ss verify "D:\Projects\Learning SSRTOS\FirstPipeline" --simulation
```

`build` 生成普通镜像，`test` 另建仿真镜像。定义了 `[self_test]` 的 ARM 工程须检查结束码和异常次数。测试失败时 CLI 返回非零，成功报告留在 `.ss/simulation/report.md`。`verify` 独立复核相应目录中的已构建产物。请勿把仿真镜像烧入开发板。含物理引脚或外设的模板须先核对硬件，禁止未经确认连接与烧录。

## 基础与通信

| 模板 | 从哪里开始 | 验收要点 |
| --- | --- | --- |
| [minimal](minimal) | blink.c | 单线程心跳，无外部引脚，QEMU 启动检查 |
| [minimal_led](minimal_led) | led.c | 参考板 PD12，交叉编译，实板需确认 LED 引脚与极性 |
| [c_app](c_app) | encoder.c | 2 tick 一次边沿通知，检查完整 64 个脉冲和状态交替 |
| [rust_app](rust_app) | filter.rs | 安全 Rust 的八点均值和 tick 回绕差值，最后八点的均值为 73 |
| [mixed](mixed) | servo.c、controller.rs | C 经 C ABI 调用 Rust，Rust 回调 C，覆盖 i32 极值、饱和与零偏差 |
| [ipc](ipc) | pipeline.c | 信号量启动、事件组合与消费、队列阻塞、互斥统计和完成通知，校验平方和 89440 |
| [dynamic](dynamic) | frames.c | 32 次按帧分配工作线程、队列和私有缓冲，检查配额、清零、旧句柄与输出 |
| [components](components) | sensor.c、filter.rs | C 发布、Rust 过滤，读取序号和代数，配置决定通道 |
| [bus](bus) | publisher.c、worker.c、archive.c | 状态直连、双队列主题、停读与部分投递、过期失效、RPC 的单请求和序号约束 |
| [driver](driver) | max6675.c | 外接热电偶转换器，主机检查译码，实板需指定 SPI 与片选接线 |
| [shell](shell) | system.toml | USART2 控制台、应用命令、日志、参数、工作队列、静态文件和生命周期 |
| [incremental](incremental) | system.toml | 变更源应用头文件，比较依赖闭包、独立镜像和全局检查 |

`bus` 的投递掩码对应 `[[connections]]` 声明顺序。第二次写入的 `delivered = 3` 表示直连状态和工作队列成功，`failed = 4` 对应已满的归档队列。应用收到 `SS_PARTIAL` 时直接重试整个扇出会导致重复处理。实例通过 RPC 在独立通道上读取总和 42。

`dynamic` 中热路径仅用事先设置上限的资源。应用堆指针释放后停止使用，线程结束不代为回收其未释放的独立对象。Standard 进程内指针与身份检查不能提供 MPU 隔离。

## 平台

[f103](f103)、[g474](g474) 和 [h743](h743) 提供 STM32 移植参考，配合 [硬件测试](../tests/hardware) 和 [架构仿真](../tests/simulation) 使用。[amp](amp) 是双核 RV32 virt 实验工程。[esp32c3](esp32c3) 和 [esp32s3](esp32s3) 的仿真入口同时执行 RAM 与 ROM 启动。参见 [多核说明](../docs/MULTICORE.md)。
