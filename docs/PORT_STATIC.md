# 移植代码的离线检查

[移植指南](PORTING.md) · [检查入口](../scripts/check-port-sources.py) · [错误注入](../tests/host/port_static.py)

维护仓库的移植层时先做本页的检查。检查对象是源码、目标库及汇编接口，和某块板当前是否上电无关。新平台的维护者负责补齐实际处理器、芯片、板卡及其运行假设的证据。既有 Protected 工程仍执行构建、Lean、影响分析和最终映像检查。

## 使用

在完整源码根目录运行。只做第一步时，电脑上无需安装固件工具链。Python 3.11 以上版本需能导入 tree-sitter 和 tree-sitter-rust。版本与安装方法参见[既有检查环境](../tests/assurance/README.md)和 [Windows 依赖锁](../tests/assurance/requirements-win.lock)。

```powershell
python scripts/check-port-sources.py
python scripts/check-port-sources.py --rust --cross
python tests/host/port_static.py --rust --cross
```

两个开关可以单独使用。检查器逐个启动已有的本地编译工具，在临时目录生成并销毁检查文件。它不会运行固件、仿真器或 Lean，也不访问调试器和串口。

|范围|需要的工具|PASS 覆盖的判据|
|---|---|---|
|默认源码检查|Python 与上述解析器|检查内核的 Cargo 直接依赖、禁止不安全代码的声明、目标专属标识和源文件重定向。核对四种参考配置、保留计时器与中断、编译开关、异常 ABI、系统调用和寄存器表达式|
|`--rust`|Rust 1.90 及本地 thumbv7m-none-eabi、thumbv7em-none-eabihf 标准库|依次对 core、kernel、arch/arm 库、driver、platform/stm32 执行无链接的元数据类型检查，检查 STM32 默认和全特性配置。拒绝编译告警及直接依赖漂移|
|`--cross`|GNU Arm 14.3.Rel1 的 gcc、objdump、objcopy、nm|使用仓库中的 entry.S、syscalls.S、link.ld.in，检查向量、复位、现场保存恢复、系统调用机器指令、异常栈位置及溢出拒绝。另单独组装全量系统调用对象，复核每个入口的符号位置、R12 操作码和返回方式|

交叉链接使用只含未定义指令陷阱的钩子补齐 Rust 端符号，夹具不具备运行能力。检查结果中的 ELF 摘要只标识夹具，不可当作可烧录固件的身份。全量调用对象用于检查跨特性的编号冲突，不表示所有特性可在任一运行模式下一起启用。

|参考配置|检查的汇编分支|
|---|---|
|F103C8|Standard 的直接 tick 分支。Protected 缺少本仓库要求的硬件适配，此处为 N/A，配置工具须拒绝|
|F407VE、G474RC、H743ZI|各检查 Standard 的直接 tick 分支、Protected 的计费分支，以及开启预算轨迹的同一 Protected 分支|

## 保存和判读结果

```powershell
python scripts/check-port-sources.py --rust --cross --json |
  Set-Content -Encoding utf8 port-static.json
$LASTEXITCODE
```

- 退出码 0 表示选中的检查 PASS。1 表示已发现不一致或输入失效。2 表示缺少某个请求的工具、目标库或执行超时，相关结果为 UNKNOWN。失败优先于未知。未选的可选检查和没有相应适配的夹具为 N/A。
- `checks.inputs.evidence` 汇总受查文件的相对路径及原始内容摘要，`checks.checker.evidence` 标识检查器源码。保留工具版本、检查开关和对应 Git 修订。检查前后输入或检查器发生变化时，报告失效。发布证据时同时保存完整源码或可取得的提交。
- `hardware_status` 保持 UNKNOWN。硬件运行情况应查对应板号及固件摘要的实测报告。`lean_execution`、`firmware_execution` 在这个静态工具的范围内为 N/A。

## 修改接口时

1. 先在 [参考清单](../scripts/port_static/__init__.py) 复核芯片可用的连续内存、时钟、IRQ 数和 CPU ABI。新处理器不能直接套用这四个 Cortex-M 目标的假设。
2. 增加系统调用时，复核 C 声明、汇编存根、Rust 分派、镜像复核器及 [ABI 清单](../scripts/port_static/abi.py)。新功能开关的分派关系见 [destination](../scripts/port_static/source.py)。清单变更须独立审查，不能根据正在检查的源文件自动刷新预期值。
3. 改变计时器、异常入口、栈布局或编译工具后，审阅 [计时器表达式](../scripts/port_static/timer.py) 和 [反汇编判据](../scripts/port_static/cross.py)。有意替换为等价写法也可能要求复核。先确认原检查仍能拒绝相关错误，再扩展支持。
4. 使用 [ss port check 与配置测试](../tests/host/port_contract.py) 检查具体工程。完整的 runtime.rs 还依赖工程生成的绑定。静态工具检查它的语法树与特定接口，不对生成后的整个固件作类型、时序或行为保证。

本工具保守核对约定的声明、语法树结构、部分表达式与指令序列。它不能证明路径可达性、任意宏展开行为、总线和缓存的物理行为、所有中断交错、故障恢复成功率或时间上界。对这些问题应结合对应的测试、实板记录和模型假设分别判断。

## MPU 重建的块填充

`ss_arch_irq` 在外设中断尾部返回。MPU 链接夹具另有 `ss_arch_fill_blocks`。检查器按两个符号分别核对 IRQ 和填充函数，验证后者恰有 22 字节、零块返回目标、R4/R5 保存与恢复、寄存器数据来源、两次 STMIA、块数递减及回跳目标。无 MPU 的直接节拍夹具不应含此符号。指令布局变更需重新审查期望序列及变异用例。

`python scripts/check-cortex-m.py ports` 运行源码、类型、链接与负例。`python scripts/check-cortex-m.py cpu` 另外执行 QEMU，详见 [RAM 重建检查](RAM_RESTART.md)。两组可分别运行，移植静态结果不依赖硬件、仿真或形式化结果。
