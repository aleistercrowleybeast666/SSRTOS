# 决策记录

## 001 可信边界与依赖

内核与通信算法使用可在主机测试的 no_std Rust。特权指令、上下文和 MMIO 留在移植层。公开接口按任务书的分层前缀，内部 C 名称按 AGENTS.md。没有引入其他 RTOS。单核以独占可变借用表达临界区，架构代码负责真实串行化。

## 002 首个参考目标

使用 STM32F407VGT6 参考内存及复位 HSI，未指定用户板引脚。QEMU 的 Netduino Plus 2 模拟 STM32F405，可核对共用的 Cortex-M4F 指令路径。其结果不能证明 F407 板级时钟、引脚或未模拟外设。软件工具与下载缓存优先放在工作区 .tools，不写入仓库。

## 003 异常帧与编译

线程使用 PSP，异常使用 MSP。关闭惰性 FPU 压栈，按 EXC_RETURN 的扩展帧标志保存 s16–s31，硬件负责低浮点寄存器。PendSV 写入前检查原栈、余量和哨兵。向量基址与链接脚本一致。构建器使用 rustc 的 no_std rlib/staticlib 和 ARM GCC，显式列出每条命令。链接使用不可执行栈标志，ELF 的 GNU_STACK 为 RW。真实执行权限仍取决于 MPU。

参考资料包括 [ST RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f4xx-reference-manual-stmicroelectronics.pdf)、[ST PM0214](https://www.st.com/resource/en/programming_manual/pm0214-stm32-cortexm4-mcus-and-mpus-programming-manual-stmicroelectronics.pdf) 和 [QEMU STM32 支持清单](https://www.qemu.org/docs/master/system/arm/stm32.html)。

## 004 QEMU 计时基准

阶段 G 回归中，默认 QEMU 墙钟模式下 FPU 探针有一次退出码 4，旧版本同时用此码表示寄存器不符和低优先级线程没有执行机会，无法复原具体原因。原镜像随后在默认模式 8 次、指令计时模式 3 次均通过。拆分为错误码 4 和 6，固定 -icount shift=0,align=off,sleep=off，重新执行 20 次均通过。保留两个条件，未放松断言。指令驱动的虚拟时间不用于比较真实板卡延迟，实板仍需压力测试。
