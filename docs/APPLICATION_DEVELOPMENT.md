# 从传感器示例到自己的应用

这里从一个 C 采样线程和一个 Rust 滤波线程开始，加入第三个应用。全程不需要调试器。先按 [Windows 环境](WINDOWS.md) 配好工具链，在 SDK 目录打开 PowerShell 7。

```powershell
. .\scripts\env.ps1
$p = 'D:\Projects\MyController'
ss new $p components --mcu STM32F407VET6
ss validate $p
```

目录应当尚未存在。`--mcu` 会选用内部时钟、无外部引脚的 `SWD-HSI` 工程。`components` 同样可选 STM32G474RCT6 或 STM32H743ZIT6。初次上板先读[板卡核对步骤](../README.md#第一次上板)。

## 按应用分别开发

新建时可指定 `ss new D:\Projects\DataChain components --mcu STM32F407VET6 --app-folders`。同一份应用可以放入多个工程。这个开关只影响模板首次落盘，已有工程继续使用 `system.toml` 中的路径。兼容旧脚本，CLI 不传选项时仍保留模板的原目录。当前支持 `minimal`、`components`、`mixed`、`rust_app`、`bus`、`driver`、`protected_app`、`protected_small`、`protected_device` 和 `protected_records`。

- 应用代码放 `apps/<应用名>/`。C 线程引用自己的 `ss_config.h` 和本地端口常量，Rust 使用 `SS_APP_CONFIG`。应用只依赖自己的输入输出契约。连接、订阅、实际外设绑定和监督关系由集成方在两份顶层 TOML 中配置。
- 私有头文件与源文件同目录。多个应用共用的数据布局放 `include/`。`apps/` 内的 C 文件可直接引用这些公共头文件。不要把另一个应用的全局变量、内部函数、端口编号或具体设备号当成跨应用接口。监督应用按职责单独声明目标。
- 先改 `[[apps]]`、`sources`、`threads` 和端口，再改 `[[connections]]`。使用 `ss scaffold <工程>` 预览，核对后加 `--apply`。它可在 `apps/` 下创建缺失的单源入口，不改已有文件，不替你写驱动。按下面的平铺示例练习时保持原命令即可。
- 复验可运行 `python tests/host/app_folders.py --build`。该用例保留 C、Rust 两端源码，改应用名并把直连换成主题，随后登记两个独立目录的线程。验证包括目标构建、镜像复核和 QEMU。

## 添加一个 C 线程

把下面一段追加到 `system.toml` 末尾。`apps` 定义资源归属，`threads` 决定谁参与调度。这里的优先级数值越小越优先，后台线程用 12。一个应用可以在同一个 `threads` 数组中再加其他入口，每个线程各有自己的栈。应用内的 C 文件能共享状态，访问并发数据时仍需同步。

<!-- tutorial:application -->
```toml
[[apps]]
name = "heartbeat"
sources = ["heartbeat.c"]
threads = [{ entry = "Heartbeat_Run", priority = 12, stack_bytes = 1024 }]
```

把下面的代码保存为工程内的 `heartbeat.c`。路径相对工程目录。`ss_kernel_time_sleep` 的单位是内核节拍。模板的 `tick_hz = 1000`，因此每次休眠请求是 100 个节拍。线程被唤醒后还要等待处理器可用。局部计数便于调试器观察，不占用外部 GPIO。

<!-- tutorial:heartbeat.c -->
```c
#include "ss_kernel.h"

void Heartbeat_Run(void)
{
    volatile uint32_t pulses = 0u;
    for (;;)
    {
        ++pulses;
        if (ss_kernel_time_sleep(100u) != SS_OK) { return; }
    }
}
```

```powershell
ss validate $p
ss build $p
ss verify $p
ss report $p
ss test $p
ss verify $p --simulation
```

前四条检查实际板卡的固件。后两条需要 QEMU 和 Arm GDB，执行模板原有的传感器序号、代数和滤波值断言。仿真通过能说明这些断言成立，不能证明新增线程的周期。需要观察运行次数时，可在自己的测试工程给线程加输出端口和独立观察者。用 `python tests/host/tutorial.py` 可从本文提取两段源码并重放上述检查。

## 扩展已有工程

- **补齐入口**　在应用表登记新源文件和入口后，可用 `ss scaffold $p` 预览缺失骨架，再用 `ss scaffold $p --apply` 写入。检查变更后填入业务处理。移除应用时同步移除它的路由、监督关系、权限与时间窗，再次运行 `ss validate`。
- **写 Rust 线程**　参考 [filter.rs](../examples/components/filter.rs)。使用 `#![no_std]`、`include!(env!("SS_APP_CONFIG"))` 和 `#[no_mangle] pub extern "C" fn`。入口名和 TOML 一致。C 使用 `ss_config.h`，Rust 使用编译时常量，两个语言共用一套资源编号。跨语言数据要明确宽度、布局、字节序和版本。
- **接入通信**　[Components](../examples/components/system.toml) 中 `sensor.sample` 直达 `filter.reading`。`State` 只保留最新值。要保留历史可改为 `Queue`，同时设 `shared = false` 和明确容量。溢出必须由应用处理。参考 [Bus](../examples/bus/system.toml) 将输出登记为主题并把来源改成 `@主题名`，可增加多个独立消费者。一个输入只允许一个写者。跨语言大消息、时间戳和共享读者见[结构化端口](RECORD_PORTS.md)。
- **使用片内外设**　先在 `hardware.toml` 核对时钟、引脚复用和设备，再在目标应用 `permissions` 中授予最小权限。参考 [C 与 Rust 分步收发](../examples/stepped_io/README.md) 和[推进、超时与中止](STEPPED_IO.md)。返回 `SS_WOULD_BLOCK` 时保留原事务状态，适时让出 CPU，设置自己的等待限制。不要使用示例引脚直接接通负载。
- **加入外部芯片驱动**　[驱动包](DRIVER_PACKAGES.md)用 `driver.toml` 登记所需总线与权限。先审查来源和权限差异，再在应用内或独立驱动应用中使用。参考 [SPI 回环](../examples/driver/README.md)。普通应用源码由集成方管理，不自动成为官方驱动。
- **接入服务**　先读[服务指南](SERVICE_GUIDE.md)选择日志、命令、Shell、工作队列等组件。业务解析尽量留在应用线程。设备上的调试命令入口须由工程决定如何开放与授权。

## 从 Standard 转到 Protected

本例采用 Standard。若需要隔离，建议先创建 `ss new D:\Projects\Isolated protected_records --mcu STM32F407VET6`，对照其[配置](../examples/protected_records/system.toml)逐个搬入应用。给每个应用分配 Flash、RAM、运行窗口和预算，给每个线程配置栈、预算、补充周期与截止时间。确认硬件具备 MPU 和预算触发能力。保留静态资源、权限、O0、禁用 LTO、Lean 和影响检查。修改模式后必须重建复核，不能复用旧 ELF。

应用是隔离单位，线程共享本应用的内存。Standard 中的静态可见性和 API 权限本身无法提供 MPU 隔离。Protected 的系统调用核对调用方、参数和权限。查看 `.ss/build/report.md` 了解资源占用，用 `ss verify $p --json` 查看制品、平台和项目各自的证据。自己的任务时限需结合实测与[时间假设](TIME_PROTECTION.md)评估。

### 监督其他应用

在 `supervises` 中声明目标，C 使用 `SS_PEER_<大写应用名>`，Rust 使用 `PEER_<大写应用名>`，避免与运行状态同名。关闭 LTO 并保留私有段边界。暂停保留上下文，时间继续推进，已经发出的外设操作可能继续。停止与重启在内核栈处理，按配置取消事务、清等待与资源，使旧端口内容失效，再核对是否可重建。启动重装数据、清除未初始化变量、重建线程栈和入口并更新代数。故障停止后按策略重新启动。已提交到外部的物理操作不能撤回。详见[故障与恢复](PROTECTED.md)。

## 用脚本或 SSStudio 编辑同一份源码

`ss new` 除原模板外创建 `apps/`、`include/`、`drivers/`、`tests/` 和空的 `cubemx/`。源码仍由 `system.toml` 的 `apps.sources` 指定，单纯把文件放进目录不会编译。下例在另一个空目录里练习创建、保存和重命名。用 PowerShell 7 运行。

```powershell
$p = 'D:\Projects\SourceDemo'
ss new $p minimal --mcu STM32G474RCT6
$index = (ss source $p --json | ConvertFrom-Json).data
$job = @{ revision=$index.revision
          path='apps/sample.c'
          edit=@{ action='create'
                  app='blink'
                  text='unsigned Sample_Read(void) { return 1u; }' } }
$job | ConvertTo-Json -Depth 5 -Compress | ss source $p --edit --json
$file = (ss source $p --read apps/sample.c --json | ConvertFrom-Json).data
$job = @{ revision=$file.revision
          path=$file.path
          edit=@{ action='save'
                  digest=$file.digest
                  text='unsigned Sample_Read(void) { return 2u; }' } }
$reply = ($job | ConvertTo-Json -Depth 5 -Compress | ss source $p --edit --json | ConvertFrom-Json)
if (-not $reply.ok) { throw $reply.message }
$job.edit = @{ action='rename'
               digest=$reply.data.digest
               to='apps/measure.c' }
$job | ConvertTo-Json -Depth 5 -Compress | ss source $p --edit --json
ss build $p
ss verify $p
```

可操作工程根目录、上述目录中除 `cubemx` 外的源码、`src/` 和已经声明的翻译单元。路径用 `/`，只编辑 UTF-8 文本，单文件上限 2 MiB。创建 `.c` 或 `.rs` 时可指定所属应用，省略则只创建文件。`.h` 不加入编译清单。重命名会同步修改应用引用，头文件的 `#include`、Rust 模块名和驱动包配方需单独维护。驱动包拥有的文件需要在包内改名后重新导入。旧源码和配置按需分别保存在 `.ss/backups` 下，响应中提供备份路径。

`revision` 覆盖两份 TOML，`digest` 覆盖当前文件的原始字节。出现 `SS023` 时重新读取并合并，不要盲目覆盖。工具操作受工程锁保护。跨文件改名先放置新副本，发布配置后再移除原件。断电或其他编辑器同时写入时不能保证多文件原子性，遇到 `SS024` 请检查保留的原件、备份和最新清单。编译失败时查看 `--json` 的 `diagnostic`，可定位的工程内错误包含相对文件、行和列，`message` 保留原始编译器输出。每次改动后重新构建并复核。
