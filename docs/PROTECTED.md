# Protected 与 Standard 的 MPU 路径

**本版只生成 PROTECTED_DEV_UNVERIFIED 开发镜像。** `ss build` 对正式 Protected 返回 SS403。只有显式指定 `--protected-dev` 才允许开发构建，固件和报告保留未验证标记。Standard 可独立启用 MPU，仍是 Standard。

每个应用有独立链接脚本、ELF、map、bin 与应用内 SVC 入口。Flash 和 RAM 容量为对齐的二次幂；Builder 从高地址分配，预留内核低地址和独立异常栈，输出 partitions.json。装配时以二进制节嵌入已链接应用。app_0 是 TOML 顺序第一个应用。没有跨应用 LTO，应用只能链接本镜像内的定义。每次切换设置三条 ARMv7-M MPU 映射。

|区域|用户访问|
|---|---|
|本应用 Flash|只读、可执行|
|本应用 RAM 与线程栈|读写、禁止执行|
|当前栈底 32 B|禁止，覆盖 RAM 映射|

内核和外设依赖特权默认映射。线程使用非特权 PSP，异常使用 MSP。切换保存 EXC_RETURN、通用寄存器和浮点扩展，恢复无浮点帧时清除浮点寄存器。系统调用从实际线程确定身份，检查对象、应用和输出指针。应用内线程彼此不隔离。MPU 不能检测应用区域内的任意 C 数组越界，也不能替代 DMA 控制器权限。

MemManage 等可归属的线程故障记录异常号、应用、线程、代数、tick、PC、SP、CFSR、有效的故障地址和 EXC_RETURN。栈不可靠时不解引用保存的 PC。保留最近 8 条，故障重启连续两次后再故障则停止。内核栈、不可归属或严重系统故障停机。不能重做已发生的外部副作用。

开发版本尚未建立预编译 Rust core、compiler_builtins 和 libgcc 的完整认证来源链。保留 section GC 的使用记录。O0 不能证明机器指令与源码一一对应。
