# 决策记录

## 001 可信边界与依赖

内核与通信算法使用可在主机测试的 no_std Rust。特权指令、上下文和 MMIO 留在移植层。公开接口按任务书的分层前缀，内部 C 名称按 AGENTS.md。没有引入其他 RTOS。单核以独占可变借用表达临界区，架构代码负责真实串行化。

## 002 首个参考目标

使用 STM32F407VGT6 参考内存及复位 HSI，未指定用户板引脚。QEMU 的 Netduino Plus 2 模拟 STM32F405，可核对共用的 Cortex-M4F 指令路径。其结果不能证明 F407 板级时钟、引脚或未模拟外设。按用户给出的目录偏好，工具链与下载缓存放在 D:\Tools\Environment 下，环境脚本也允许通过 SS_TOOLS 重定位，不写入项目仓库。

## 003 异常帧与编译

线程使用 PSP，异常使用 MSP。关闭惰性 FPU 压栈，按 EXC_RETURN 的扩展帧标志保存 s16–s31，硬件负责低浮点寄存器。PendSV 写入前检查原栈、余量和哨兵。向量基址与链接脚本一致。构建器使用 rustc 的 no_std rlib/staticlib 和 ARM GCC，显式列出每条命令。链接使用不可执行栈标志，ELF 的 GNU_STACK 为 RW。真实执行权限仍取决于 MPU。

参考资料包括 [ST RM0090](https://www.st.com/resource/en/reference_manual/rm0090-stm32f4xx-reference-manual-stmicroelectronics.pdf)、[ST PM0214](https://www.st.com/resource/en/programming_manual/pm0214-stm32-cortexm4-mcus-and-mpus-programming-manual-stmicroelectronics.pdf) 和 [QEMU STM32 支持清单](https://www.qemu.org/docs/master/system/arm/stm32.html)。

## 004 QEMU 计时基准

阶段 G 回归中，默认 QEMU 墙钟模式下 FPU 探针有一次退出码 4，旧版本同时用此码表示寄存器不符和低优先级线程没有执行机会，无法复原具体原因。原镜像随后在默认模式 8 次、指令计时模式 3 次均通过。拆分为错误码 4 和 6，固定 -icount shift=0,align=off,sleep=off，重新执行 20 次均通过。保留两个条件，未放松断言。指令驱动的虚拟时间不用于比较真实板卡延迟，实板仍需压力测试。

## 005 服务执行域与可选依赖

将命令解析、格式化、静态 ROM 文件和串口处理放在 console 应用，在内核中仅传递定长记录。命令处理函数编入各自的应用，受所属应用的 MPU 和时序策略约束。未启用控制台时不生成表。环形日志按应用分配。看门狗是软件告警，不接真实 IWDG，不抵御内核停摆。

研究了 [FatFs](https://elm-chan.org/fsw/ff/) 的磁盘接口和 [littlefs](https://github.com/littlefs-project/littlefs) 的原始 Flash 方案。当前没有已确认的实际块设备、擦除粒度和电源故障约束，选用 [embedded-sdmmc 0.9.0](https://docs.rs/embedded-sdmmc/0.9.0/embedded_sdmmc/) 的无堆 FAT 卷接口，限制到根目录短名、一次一个打开文件。测试使用内存实现的 512 字节块设备和真实 FAT16 格式。数据写入未声称抵御断电。

[smoltcp 0.12.0](https://docs.rs/smoltcp/0.12.0/smoltcp/) 提供 IPv4 和 UDP 报文解析、生成和校验。示例实现固定对端、512 字节上限、禁分片、强制接收校验和，无以太网 MAC、DHCP、路由或物理网络测试。传输端口约束不能验证对端身份。

固件候选包为 SSU1、目标 ID、版本、长度，三个 u32 小端字段后接固件和 64 字节签名。使用 [ed25519-dalek 2.2.0](https://docs.rs/ed25519-dalek/2.2.0/ed25519_dalek/struct.VerifyingKey.html#method.verify_strict) 严格校验头部和全体固件。调用者必须提供外部可信公钥、目标、已确认版本、允许长度和不可变暂存区。生产仍需可信启动、掉电保护、密钥管理、防回滚存储、镜像检查和恢复测试。此库不提供烧录或自动激活。所有可选第三方库均仅允许 Standard，并由 Cargo.lock 固定具体版本。

## J · 构建证据与上次成功产物

早期构建直接写入输出目录，中途失败可能留下互不匹配的 ELF、配置和应用映像。现为单工程文件锁加同卷暂存目录，全部检查后轮换，保留上一次成功产物。清理只处理有签名标志的自有目录。串口与调试之外的固件读取先用 verify 复核，再比较私有副本摘要。多文件断电一致性和外部篡改不能仅由本机摘要保证。

影响分析以实际编译依赖、权限、时间与通信关系为依据。机器码稳定只作为一项证据。未建立签名基线和契约充分性证明前，每次重做全套检查。单头文件变更实验确认两份无机器码变动的 ELF 与 BIN 保持一致，但其中的消费者仍进入复查范围。异常优化参数、预处理宏注入和损坏证据均有独立反例。

## K · Windows 独立宿主与共享编辑器

本机有 Windows .NET Framework 编译器和 WebView2，Rust 为 GNU 主机，未发现 MSVC C++ 构建工具。依据 [Tauri Windows 环境要求](https://v2.tauri.app/start/prerequisites/) 比较依赖后选用 C# WinForms 作为薄宿主，避免额外安装一套 C++ 构建环境。核心 CLI、TOML 仓库和 TypeScript 界面不依赖 WinForms。桌面负责本地选择文件、启动白名单命令及窗口生命周期。使用 [WebView2 本地虚拟主机](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/working-with-local-content) 并按 [WebView2 安全建议](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security) 检查来源、关闭宿主对象和外部导航、设置内容安全策略。该边界不能替代对本机 SDK 和工程源码的信任。

编辑协议由 CLI 定义，表单修改、TOML 预览、迁移和保存都重新进入 Rust 校验器。编辑时只保留内存中的连接图布局，无需维护第三份工程配置。首轮原生测试在 WebView2 159.0.4402.55 上完成新建、读取、保存、显示连接、检测、构建、分析和复核。桌面用户数据放在工具缓存，构建器只将实际产品和中间素材置于工程。

## K · VS Code 工作区与报告一致性

扩展采用 [Webview](https://code.visualstudio.com/api/extension-guides/webview) 加载相同的静态界面，只允许扩展内的 web 资源，脚本使用一次性随机值。按 [工作区信任接口](https://code.visualstudio.com/api/extension-guides/workspace-trust) 区分静态语言提示与执行权限。未授信工作区不运行命令行或项目代码。[集成测试](https://code.visualstudio.com/api/working-with-extensions/testing-extension) 在隔离目录安装 VSIX 后使用扩展测试宿主分别验证受限行为和完整功能。[测试进程的信任开关](https://code.visualstudio.com/docs/editing/workspaces/workspace-trust) 仅用于脚本本次建立的 Minimal 工程，不设置全局信任。

命令面板和工作台可能同时请求报告。原有独占锁使两次只读请求相互拒绝，扩展安装测试中连续执行影响分析和打开报告时复现。现在只读查询在读取配置前取得共享锁，生成、保存、发布和清理仍使用独占锁。工作台在收到外部命令结果时按配置版本重新读取证据，仅在 ELF 与 BIN 摘要同时匹配时显示复核通过。未保存的工作台草稿不会被命令覆盖。

## L1 · 架构目标与外围 IP 分开选择

过去 C、Rust、链接脚本、向量表和固件检查器分别假定 F407，换成 M3 后会选择错误的浮点 ABI。现在用明确的订货号配置目标、复位时钟、有效 RAM 区域和 IRQ 范围，验证器另从实际 ELF 检查 EABI、向量数、异常栈和地址。修改硬浮点标志但保留全部可烧录字节的反例已被拒绝。GPIO 按 IP 区分，定时器基准和老式 USART 的分频、状态处理在 F1/F4 间共用。桌面端与 IOC 通过同一引脚掩码限制候选引脚。构建读取两份 TOML 前即取得锁，防止与保存并发造成配置和证据取自不同版本。

## L2 与 L3 · 按系列选择外设寄存器、缓存和链接地址

G4 和 H7 的 FDCAN 支持相同的消息格式，控制器和消息 RAM 的偏移却有差别。共同实现只接受每种已知布局，寄存器模型分别核对寻址、DLC、消息状态和有界超时。G4 的 ADC 校准、TIM1 主输出和 DMAMUX 单独验证。H7 需要先判断内存域和主设备可达性，再按整条缓存行移交所有权。实际 UART 发送只接受内核固定暂存区，不对不受控地址做失效操作。

H743 的参考 RAM 位于 AXI SRAM，备用方案 DTCM 禁用 DMA1。M7 代理机需要另一套启动地址，因此目标描述提供带构建类别的映射，链接器、分区、Lean 实例和独立检查器各自使用它。binutils 对低地址镜像会输出 HEX 第 03 类段式入口。检查器按 CS × 16 + IP 解码，要求入口唯一且与 ELF 相符。测试覆盖等价入口、错误入口、混合重复记录和四个独立应用的 M7 故障隔离。

初次 H7 IOC 导入测试发现，仅启用 DMA、尚未分配应用权限时，LTO 和段回收会消去计划保留的暂存区。此时检查器正确拒绝了镜像。现在仅在配置 DMA 时保留对应输入段，并从 .bss 符号核对 64 字节容量、32 字节对齐、RAM 和 AXI 边界。导入后再次构建通过。移除符号但保留烧录内容的反例被拒绝。报告分别列出硬件选区、实际基址、缓存配置和 DMA 地址。

## M2 · 双核可执行模型与独立链接检查

仅在宿主并发测试队列不能覆盖中断屏障、陷阱帧或每核异常栈。因此增加基于本机 QEMU virt 的静态双核测试，仍由两份配置驱动同一 ss 工具。其内存布局、CPU 实验状态和物理操作限制独立于 ARM。主机集成测试修改了可执行文件里一个线程的 CPU 号，保留配置摘要，检查器从任务表中发现了不一致。Windows 上一次 rust-lld 并行链接在写完映射文件后挂起。RV32 链接使用单工作线程，三次冷构建与运行全部完成，BIN 相同。

跨核权限反例初次测试将 Busy 写成了期望的 Denied 数字。Rust 应用 SDK 现直接依赖 ss-core，公开具名错误常量，避免在应用中重复易错数字。F407 混合应用及开发版恢复、双核交互和工作区测试已重跑。

## M3 · ESP 的镜像和模拟器边界

RV32 virt 的平坦 BIN 不适用于 C3，两种片上 RAM 在指令与数据总线上有别名。选择两段非重叠、由启动 ROM 直接装载的实验布局，免去依赖其它系统的二阶段启动器。独立检查器对比 ELF、稀疏 HEX 和 ROM 文件，反例包括重新计算完校验和、摘要的错误载荷。C3 的定时器在仿真中曾于 ecall 内锁存而未再次产生上升沿。补充 syscall 尾部确认，同时单独验证长时间无系统调用时真实异步抢占。两条仿真启动路径及普通构建复核通过。未校验实板 ROM 保留区、调试器、Flash 与晶振型号或稳定性，端口仅提供 Standard 实验支持。

## M4 · Xtensa 保留窗口与两级启动试验

单纯保存可见的 a0 到 a15 会丢失还没有溢出到栈的调用者。采用 400 B 保存区记录窗口起点相对顺序的所有物理寄存器及控制、浮点状态。前台保持正常窗口 ABI，通过固定的六个向量处理自动换窗。ARM 未链接该实现。两个实验架构共享应用与调度逻辑，保持各自的帧布局和异常入口。独立探针先通过 30 层嵌套与 31 个 syscall，完整示例再叠加抢占、核间中断、计时和双向通信。将临时 ELF 的 f3 恢复源改为 f2 后，探针如期报告故障。

直接 ELF 运行最初在两核的 S32C1I 触发异常 3。比较两条启动路径后明确设置 ATOMCTL，模拟 ROM 和直载均正常。32 次双宿主线程交替启动通过。QEMU 的核间并发、RAM 别名、缓存和异常细节不能代表真实 SoC。未使用厂商操作系统。启动模型及支持边界见 [多核说明](MULTICORE.md)。

## N1 · 显式终点与预期异常数

目录位置不适合作为开启半主机能力的判据。原有内置仿真程序迁到统一 GDB 观察路径。普通应用保留启动检查，声明 self_test 后，必须等到固件主动报告结束。主机还会独立数出硬件异常次数。仿真专用调用放到 ABI 表末尾，避免改变真实调用偏移。验证器要求不返回的调用后接未定义指令保护。临时复制工程中结束码 73、预期次数多一或少一均失败，原有成功证据仍可复核。测试结果仍然依赖仿真模型与断言本身。

## N5 · 区分目标指令块路径与实板采样

[QEMU 指令计数](https://www.qemu.org/docs/master/devel/tcg-icount.html) 不能保证物理周期精度。本工程从可复核的镜像读取符号，以单指令翻译块入口记录软件区间，完整保留中途发生的中断。Windows 管道逐条传输成本较高，改为在工具缓存的临时目录分块读取完整日志。成功后只保留各区间原始样本与地址。以两个 icount 参数验证，固定参数下重复采样一致，变换条件时可见中断相位影响。

[Arm Cortex-M4 寄存器定义](https://github.com/ARM-software/CMSIS_6/blob/main/CMSIS/Core/Include/core_cm4.h) 和 [STM32F407 参考手册第 38 章](https://www.st.com/resource/en/reference_manual/rm0090-stm32f407-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=1702) 用作 DWT 适配依据。实板路径选择可裁剪的内核记录，不给应用开放计数器寄存器。每项前 32 次样本写一次，读板时暂停目标。采集占用额外资源并影响时序，限定 Standard 实验室使用。普通镜像运行于 QEMU 时，在内核 SVC 上停住读取到计数器不可用，未产生任何伪周期值。

[OpenOCD 目标状态](https://openocd.org/doc/html/CPU-Configuration.html) 与 [内存导出](https://openocd.org/doc/html/General-Commands.html) 组成只读采集计划。比对已验证镜像的所有有内容 Flash 段，避免依赖板上旧缓存或重新烧录。脚本已验证离线分支和读失败时恢复运行的路径，尚未在物理探针执行。

## N6a · 按对象种类选择 IPC

原先启用任意应用内 IPC 就会保留四组汇编入口；长度为零的数组虽不消耗对象存储，关闭种类的分派路径仍可能进入 O0 开发版。改为编译前按种类选择汇编入口、运行时处理和互斥锁维护逻辑。调用号保持不变，分类选择改变后重新链接各应用。未选择种类的调用会在链接时失败，不能依赖地址偏移。基本线程 ABI 保留 1 到 8，线程返回地址和无通知槽的错误行为保持兼容。

15 个非空组合分别以静态调用验证，关掉的入口须不在 ELF 符号中。独立验证器按配置重建应有调用号并逐字节复核指令。Protected 开发版的持锁恢复也已复测。31 种普通构建对照中，单订阅主题和同一条直连的编程字节与 RAM 预留相同，增加 8 项队列订阅后增加 224 B RAM。结果只适用于对应源码、配置和工具链。
