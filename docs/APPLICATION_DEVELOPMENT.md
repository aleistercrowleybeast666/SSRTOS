# 应用开发

```powershell
. .\scripts\env.ps1
cargo build -p ss-cli
ss new D:\Projects\MyController components
ss validate D:\Projects\MyController --json
ss build D:\Projects\MyController
```

每个源文件以项目目录为基准。普通 C 线程为无参 void 函数，Rust 使用 no_std 和公开的 extern "C" 入口。单个应用中可放多个声明的模块。Rust 线程通过 `include!(env!("SS_APP_CONFIG"))` 读取本应用常量，C 包含 ss_config.h。编译时自动添加 SDK 头文件目录，Rust 可调用 ss::sleep、ss::app 等安全包装。参见 [Components](../examples/components)。

端口只声明输入输出方向、数据类型和接受的传输语义。把例子中的 State 改成 Queue 时，设置 shared = false，修改 capacity 即可复用原来的处理代码。若使用主题，在 topics 中登记 source，把连接的 from 改为 @主题名。单个输出允许多个异构接收者，输入禁止多写。

控制其他应用须在 supervises 中列出其名称，并关闭 LTO，保留私有段边界。停止和重新启动在 PendSV 的异常栈上进行。停止时清空等待、通知、应用内对象和动态票据，使旧端口内容失效并唤醒相关等待者。启动重装 data、清 bss、重建线程栈和入口，更新代数。pause 仅暂停调度，时间继续推进。重启不撤销已经发出的设备操作。

Standard 的静态可见性和运行时权限不构成硬件隔离。不要在其他应用里引用外部私有符号。

### 监督目标命名

在 `supervises` 中声明资源后，C 使用 `SS_PEER_<大写应用名>` 作为目标编号，Rust 使用 `PEER_<大写应用名>`。旧的 `SS_APP_` 与 `APP_` 名称在不与生命周期状态重名时仍可用。比如监督名为 `running` 的应用时，C 端以 `SS_PEER_RUNNING` 访问应用，`SS_APP_RUNNING` 仍然表示运行状态。
