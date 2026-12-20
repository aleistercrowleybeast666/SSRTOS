# 不分配引脚的定时器比较

使用片内计数器与 CH1 比较单元验证定时器驱动和控制器权限。板上工程使用 F407 的 TIM2 或 G474、H743 的 TIM1。F103 的 TIM2 提供交叉构建。测试不启用定时器引脚、DMA 或中断，不验证引脚复用、电平、外部负载或实际波形。

## 配置

```toml
# hardware.toml 中的一个实例
[[devices]]
name = "TIM2"
irq = 28
settings = { init = 1, internal_pwm = 1, period_us = 60000 }
```

```toml
# 所属应用的权限
permissions = [
    { device = "TIM2", rights = ["read", "configure", "manage", "reset"], exclusive = true },
    { device = "TIM2", rights = ["write"], first = 1, last = 1, exclusive = true }
]
```

普通计数与外部 PWM 沿用原设置。只有 `internal_pwm = 1` 时才加入 122 至 125 号系统调用。此时不能指定定时器输出引脚，`period_us` 是允许的最大周期，范围为 2 到 65,535 微秒。启停、配置、复位三种权限独立，均要求独占设备。使用前需确认设备的复位时钟与平台配置。Studio 的设备卡可选“仅内部 PWM 比较”。

## 调用约定

头文件为 [ss_driver.h](../sdk/c/include/ss_driver.h)，Rust 使用 [Device](../sdk/rust/src/lib.rs)。下表省略首个设备 ID。所有调用限线程，不阻塞、不主动触发调度，外设事务在驱动临界区串行执行。检查授权最坏扫描 `G` 项，寄存器工作量有界。更新锁存的等待点在 Protected 最多读取 32 次 UIF，在 Standard 最多读取 2048 次。次数是软件放弃等待的阈值。硬件能否在该阈值内确认依赖具体时钟与负载，详见[同步等待审查](DRIVER_TIMING.md)。

|C 接口|Rust 方法|权利与端点|行为|
|---|---|---|---|
|`ss_driver_timer_configure(period_us)`|`timer_configure`|configure 0|暂停时设置周期并清空计数、脉宽和状态|
|`ss_driver_timer_run(running)`|`timer_run`|manage 0|0 停止，1 从新的周期开始。重复同一状态保持计数|
|`ss_driver_timer_reset()`|`timer_reset`|reset 0|停表，恢复配置周期和零脉宽。只重置本接口管理的计数与比较状态|
|`ss_driver_timer_query(field, out)`|`timer_query`|read 0|获取当前周期、脉宽或状态之一|
|`ss_driver_timer_read(out)`|`timer`|read 0|读取计数，计数器的名义频率为 1 MHz|
|`ss_driver_pwm_write(1, pulse_us)`|`pwm`|write 1|暂停时设置 0 到当前周期的脉宽|

字段为 `SS_TIMER_PERIOD_US`、`SS_TIMER_PULSE_US`、`SS_TIMER_RUNNING`、`SS_TIMER_COMPARED`、`SS_TIMER_UPDATED`。后三项返回 0 或 1。读标志不清除它们。设置周期、设置脉宽、复位或重新启动时发出软件更新，等待生效后清除状态，避免将软件触发的更新误报为实际计数回绕。查询是单字段读取，需要稳定快照时先暂停。计数与比较状态属于整个控制器，应用重启后应显式复位。

`SS_DENIED` 表示未获相应权限或输出地址不在允许范围。`SS_INVALID` 表示无法识别的参数、字段或越界。运行中改变周期或脉宽返回 `SS_BUSY`。未选内部模式的控制器不接受管理命令。若输出、DMA、中断或模式寄存器与内部配置不一致，管理操作拒绝继续并返回 `SS_STATE`。更新超时返回 `SS_TIMEOUT`，计数器保持停止，应在下一次使用前复位并检查结果。不要依赖失败时寄存器不变。

计数器与输出开关使用 ST 参考手册的定时器章节。[F103 RM0008](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和 [F407 RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 对应通用定时器。高级定时器还须保持主输出关闭，参见 [G474 RM0440](https://www.st.com/resource/en/reference_manual/dm00355726-stm32g4-series-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf) 和 [H743 RM0433](https://www.st.com/resource/en/reference_manual/dm00314099-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf)。

## 验证方法

```powershell
. ./scripts/env.ps1
cargo test --locked -p ss-stm32 -p ss-driver --all-features
python tests/host/timer_control.py --matrix
python tests/hardware/prepare.py f407ve timer
./target/debug/ss.exe build target/boards/f407ve-timer
./target/debug/ss.exe verify target/boards/f407ve-timer
```

- [寄存器模型](../platform/stm32/src/timer.rs)检查更新延迟、异常状态、非法周期和脉宽、设置时机、禁止输出。驱动测试分别枚举 64 种权限组合及独占标志，另测错误应用、设备和占用状态。
- [离线检查](../tests/host/timer_control.py)验证配置、SVC 裁剪和模拟采样器，未连接硬件。两份 F103 镜像仅切换内部比较选项。
- [板级工程](../tests/hardware/stand/timer.toml)有两个独立的 MPU 应用。C 所有者每轮设置不同周期和脉宽，检查实际比较、回绕、暂停稳定和参数拒绝。Rust 同伴用同一个设备号检查计数、脉宽、配置、启停、复位和查询均被拒绝。每组检查完成后通过 State 端口更新序号。C 应用要求两次有效报告间序号推进。SWD 读取端使用应用 ELF 符号、首尾序号、数值关系和两个窗口排除不完整样本。[F407VE](../tests/hardware/results/f407ve-timer.json)、[G474RC](../tests/hardware/results/g474rc-timer.json) 和 [H743ZI](../tests/hardware/results/h743zi-timer.json) 两次快照之间分别推进 240、239 和 240 轮，权限检查同伴序号分别推进 600、597 和 600。所有通道均未复用到 GPIO，未确认外部 PWM 波形。

## 体积对照

同一份 F103C8 源码与端点 0 独占权限，Standard、-Os、无 LTO，唯一改变为开启 internal_pwm。关闭时 Flash 为 6,552 B，开启后为 7,516 B，增加 964 B，两个镜像都预留 RAM 5,560 B。两者保留基础计数与 PWM 符号，仅后者包含四个控制入口。对照由 timer_control.py 的 compare 函数生成并独立复核。此数字仅适用于该构建条件和源码版本。
