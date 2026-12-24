# SSRTOS ABI v1

[按头文件查找 C 签名和对应 Rust 方法](API_INDEX.md)。索引随 SDK 生成。具体工程的可用调用由配置和最终链接结果决定。

公开函数按 `ss_层级_对象_动作` 命名。C11 使用 [ss_core.h](../sdk/c/include/ss_core.h)，Rust 使用 [ss-core](../core/src/lib.rs)。C 编译使用 -fno-short-enums。32 位小端 ARM AAPCS，带 FPU 的参考目标使用 hard float。跨 ABI 不展开异常，不传 Rust 引用、切片、枚举负载或 C 位域。

|类型|布局与语义|
|---|---|
|SsId|u16，65535 无效|
|SsTick|u32 单调模计数，单位为配置的 tick|
|SsHandle|slot u16，owner u16，generation u32，8 字节，对齐 4|
|SsRegion|base u32，size u32，8 字节。空区域和溢出无效|
|SsResult|有符号 32 位枚举。0 成功，负值见头文件。保持既有编号|

有限相对等待范围为 0 到 2147483647。0 为立即返回，UINT32_MAX 为无限等待（仅限允许的操作）。调用者与计时源须在半周期内观察有限期限。_try 不睡眠，_isr 只允许在已接入内核中断协议的中断中使用。未标注的应用调用仅限线程。所有权随句柄转移或归还结束，旧代数不可重复使用。

## ARM 线程 ABI

以下入口不允许直接从 ISR 调用。寄存器 r12 为调用号，r0..r3 为参数，r0 返回状态或标量。用户控制的参数须经内核检查。共享等待队列有界为 N 个线程，P 为 32 级优先级。阻塞时的墙钟等待时间另计。

|函数与参数|行为和错误|可调度|权限与代价|
|---|---|---|---|
|ss_kernel_time_now()|返回当前 tick|否|本线程，O(1)|
|ss_kernel_time_sleep(ticks)|相对延时，0 让出，超半周期 INVALID|是|本线程，入队 O(1)|
|ss_kernel_thread_yield()|移到同优先级尾部|是|本线程，O(1)|
|ss_kernel_thread_id()|返回 0 起的构建期 ID|否|本线程，O(1)|
|ss_kernel_job_complete()|仅周期线程。完成本次任务并等待下次释放，非法状态 STATE|是|本线程，提交 O(1)|
|ss_kernel_thread_meter(out)|栈上 SsMeter，读本线程与应用已结算的累计计数、余量、超额峰值、中断次数及 SVC 处理峰值。限物理 Protected，其他启用时间服务的 ARM 配置返回 UNSUPPORTED|否|本线程，O(1)|
|ss_kernel_thread_budget(out)|读本线程及应用剩余预算与失约，输出须为栈上 SsBudget|否|本线程，O(1)|
|ss_kernel_fault_read(age,out)|0 为最新记录。空槽 EMPTY，非法序号 INVALID，栈上输出无效 DENIED|否|本应用或监督者，O(1)|
|ss_driver_device_check(device,rights,first,last)|按当前身份查询闭区间授权，未匹配 DENIED。查询不授予额外权限|否|本应用，O(授权条目数)|
|ss_arch_simulation_end(result)|仅仿真镜像，停止测试且不返回。0 表示请求成功，仍要满足配置的故障数等条件|终止|线程专用，测试入口|
|ss_kernel_thread_exit()|终止，不返回|是|本线程，O(1)|
|ss_comm_notify_send(target,bits)|非阻塞按位或，0 位 INVALID，无槽 UNSUPPORTED，越权 DENIED|是|同应用，O(1)|
|ss_comm_notify_wait(timeout)|等待任意位，不消费，0 无位 WOULD_BLOCK，超时 TIMEOUT|是|自己的槽，入队 O(1)|
|ss_comm_notify_take_try()|取出并清零，空或没有槽返回 0|否|自己的槽，O(1)|

调度选择在无掩码过滤时通过优先级位图取队首。启用分区后最多遍历 P 级和 N 个线程。超时处理 O(N)。运行线程仍在就绪队列中。Idle 独立使用 256 字节 PSP，异常使用单独的 MSP。

## 应用内 IPC

在 system.toml 的 `[[apps.ipc]]` 中按名称声明对象。Builder 为所有者生成 ss_config.h，包含 SS_IPC_ 大写常量，Rust 对应 config.rs。下表中的对象必须属于当前应用，类型与操作一致。错误含 INVALID、DENIED、WOULD_BLOCK、TIMEOUT。等待允许 FOREVER。所有入口均限线程，均可能在产生唤醒或阻塞时调度。

|接口|参数、阻塞和额外错误|上界|
|---|---|---|
|ss_comm_semaphore_take / give|对象 ID，take 另带 timeout。give 优先直接授予等待者，超容量 FULL|take O(1)，give O(N)|
|ss_comm_mutex_lock / unlock / repair|对象 ID，lock 另带 timeout。死锁 DEADLOCK，递归溢出 OVERFLOW。OWNER_DIED 时已接管不一致的锁，修复数据后调用 repair|M 个互斥锁的继承传播保守上界 O(M·N²)|
|ss_comm_queue_send|ID、u32 值、timeout。reject 返回 FULL，fault 返回 FAULT，drop_oldest 覆盖最旧，block 可睡眠|O(N)|
|ss_comm_queue_receive|ID、对齐的当前线程栈上 u32 输出地址、timeout。等待期间不得挪用该地址。空队列可睡眠|O(N)|
|ss_comm_event_post / clear|ID、置位或清除的掩码。先传播[事件链](EVENTS.md)，再按线程 ID 仲裁消费，最后处理等待集。clear 不传播|未接线时 post 扫描 N 个线程，接线后另计事件组、连接和等待集。clear O(1)|
|ss_comm_event_wait|ID、非零掩码、ANY 或 ALL，可按位并 CONSUME、timeout。匹配后按配置清除|O(1)|
|ss_comm_stream_write_try / ss_comm_stream_read_try|ID、字节地址、长度、实际长度输出。允许部分成功。未传入任何字节时返回 FULL 或 EMPTY|O(B)|
|ss_comm_message_send_try|ID、字节地址、长度。FULL 时整条拒绝|O(B)|
|ss_comm_message_receive_try|ID、可写地址、容量、长度输出。EMPTY 无消息，OVERFLOW 保留消息并给出所需长度|O(B)|
|ss_comm_waitset_wait|ID、可写 u32 位图、timeout。未就绪且 timeout 为零时返回 WOULD_BLOCK，否则等待可读事件或 TIMEOUT|检查 O(S)，可能触发调度|

### 字节流、消息与等待集

[frames](../examples/frames) 有完整的 C 和 Rust 调用。字节数组和独立的对齐 u32 输出放在当前线程活动栈内，不能重叠。每次 1 至 256 B，长度越界返回 INVALID，位置不合法返回 DENIED。写入时调用者先初始化源字节。空间不足或无数据时流接口将实际长度置零，部分成功返回 OK 及已传输的长度。消息接收在成功时写入实际长度，EMPTY 时写 0，OVERFLOW 时保持目标数组不变。其余错误不要依赖输出值。SVC 在一次临界区内完成复制，内核栈临时数据上限为 256 B，另计调用帧和异常嵌套。

`ss::comm::{write_stream, read_stream, send_message, receive_message, wait_set}` 对应这五个入口。Rust 发送包装器通过 256 B 栈数组中转，支持只读常量。接收者提供栈上的可变切片。`MessageReceiveResult` 区分 `Received(n)`、`TooSmall { required }` 和 `Failed(error)`。

等待集按 `members` 顺序返回位图，最低位对应第一项。信号量有令牌、队列非空、事件存在任意置位、流有字节、消息有完整记录或池中有发给当前线程的块时可读。直接交接和事件消费优先。一次提交唤醒全部符合条件的等待者，唤醒时只提供快照，不预留资源。竞争读取仍可能返回 EMPTY 或 WOULD_BLOCK，需要用剩余超时重试。取消或超时后不可把旧位图当成可读承诺。

B 为传输长度，S 为最长成员数，N 为线程总数。配置等待集后，每次信号量释放、队列发送、事件发布、字节写入和块转交还需要 O(N·(S+P)) 的最坏扫描。P 是成员池的总块数，未启用池时为零。实现限制 N 和 S 各不大于 32。评估关中断开销时需包含扫描、等待者唤醒、上下文切换和拷贝成本。现有周期样例不能替代本工程的费用测量。

### 固定块池与零拷贝交接

[SsBlockHandle](../sdk/c/include/ss_comm.h) 包含两个 u16 字段 slot、owner 和两个 u32 字段 generation_lo、generation_hi，占 12 B。它与 8 B 通用 SsHandle 不可互换。句柄、视图记录放在当前活动栈的不同对齐位置。下表所有调用都是线程专用的非阻塞入口，投递可能导致更高优先级线程立即运行。

|入口|参数与行为|
|---|---|
|ss_comm_pool_acquire_try|池 ID、句柄输出。取得空闲块并清零。无可用槽返回 EXHAUSTED|
|ss_comm_pool_view|池 ID、句柄指针、SsBlockView 输出。成功返回当前持有的可写 data 及字节数 len|
|ss_comm_pool_send_try|池 ID、句柄指针、接收线程 ID。成功后立即放弃原指针和句柄。接收人已退出返回 STATE|
|ss_comm_pool_receive_try|池 ID、句柄输出。领取发给自己的最早交付。没有待领块返回 EMPTY|
|ss_comm_pool_release|池 ID、句柄指针。清零并归还，过期或重复归还返回 STALE|

跨应用、伪造所有者或地址不合法返回 DENIED。槽不在指定池内、目标线程号不存在或对象类型错误返回 INVALID。代数、状态不匹配返回 STALE。应用中生成的 `SS_THREAD_入口名` 和 Rust `THREAD_入口名` 常量使用大写。Rust 通过 `ss::comm::Block::acquire` 和 `Block::receive` 取得块，用 `bytes_mut` 访问临时可变切片，用 `send` 或 `release` 结束持有期。Drop 自动尝试归还尚未交付的块。见[生命周期、复杂度与信任边界](BLOCKS.md)。

### Rust 固定容量组件

ss-comm 还提供 Stream、Messages、Mailbox、WaitSet、Shared、Pool 和 Rpc。接口见 [测试](../comm/tests/semantics.rs)。只有持有对象的唯一可变访问权时才可修改。主机多生产者用互斥区串行化，单核异常路径使用 PRIMASK。ISR 请求只能立即完成或返回 WOULD_BLOCK。使用 Request::Thread 的通用等待接口在唤醒后须以剩余时限重查条件，硬件 SVC 队列和信号量则直接交接。等待键由可信调用者分配，0x8000 起保留给互斥锁，0xfffe、0xffff 给通知和睡眠。

块池返回带所有者和代数的句柄。归还、转移或撤销后旧句柄失效，代数耗尽时退休。池中的缓冲区通过借用访问，禁止在借用结束后继续使用裸地址。RPC 仅允许授权客户请求和服务端应答，取消后迟到的回复返回 STALE。Shared 采用单写多读受控复制，必须序列化整个发布与读取操作。

## Standard 动态资源

[ss_dynamic.h](../sdk/c/include/ss_dynamic.h) 中的线程入口限当前应用。指针输出须指向调用线程栈上可写对齐空间。除线程创建/销毁会引发调度外，均立即返回，全部禁止在 ISR 调用。票据的高 2 位区分资源域，22 位代数和 8 位槽号检测过期和类型错误。用尽代数后不再复用。未配置动态资源的映像不提供这些入口。

|接口|行为与错误|代价|
|---|---|---|
|ss_app_heap_allocate(bytes,out) / free(ticket)|8 字节对齐，按首个连续空闲区分配。释放后地址失效。只允许本应用，错误含 INVALID、OVERFLOW、EXHAUSTED、DENIED、STALE|H 个槽，最坏 O(H²+字节数)，释放 O(字节数)|
|ss_kernel_thread_create(entry,priority,out) / destroy(ticket)|entry 是本应用候选入口索引，栈均分；销毁自己返回 BUSY，主动退出使用 thread_exit。持锁时触发放弃锁与修复流程|创建 O(动态线程数+栈大小)，销毁含锁继承刷新|
|ss_comm_object_create(kind,parameter,out) / destroy(ticket)|信号量参数为上限且初值 0，队列固定 8 个 u32，互斥锁和软件定时器参数为 0。持有中的锁拒绝销毁|O(对象数) / O(1)|
|ss_comm_object_apply_try(ticket,op,arg,out)|按头文件操作码读写或管理对象。定时器支持一次、周期、轮询到期次数和取消。动态互斥锁只支持非阻塞尝试与修复。空满、忙、所有者死亡均有明确状态|O(1)|

释放与清零并不使保留的 C 裸指针变得安全。Standard 下调用者必须自行停止所有引用和 DMA。

## 应用端口与生命周期

[ss_app.h](../sdk/c/include/ss_app.h) 使用每应用的局部端口号。限线程调用，输出地址为当前线程栈上对齐对象。C 为 SsSample 的 5 个 32 位字段依次是值、序号、64 位时间低高字和发布代数。每个静态连接独立保存一份数据。State 读取不消费，Queue 按 FIFO，Event 位合并，Stream 每次一字节，Buffer 每项为 4 字节，Rpc 单个在途请求。时间超过 max_age_ticks 返回 EXPIRED，零表示关闭。共享 State 选择受控复制。

|接口|行为、权限与错误|调度与上界|
|---|---|---|
|ss_app_port_write_bytes|按配置的类型和定长字节数从本线程栈复制一条记录，经授权连接发布，返回每个目的端的投递位和首个失败|非阻塞，O(字节数×连接数)|
|ss_app_port_read_bytes_try|从本应用的授权端口读取一条定长记录到本线程栈，同时返回时间、代际和序号。队列消费一条，状态读保留快照|非阻塞，O(字节数+连接数)|
|ss_app_port_write|输出 ID、值、报告。delivered 和 failed 的第 i 位对应连接 i。部分投递 PARTIAL，first_error 是第一个失败。没有授权路由 DENIED|非阻塞，可调度，O(线程数×连接数)|
|ss_app_port_read_try / ss_app_port_wait|输入 ID，read 输出样本，空 EMPTY。wait 传 timeout，醒后重读，发布者重启可能 CANCELLED|只有 wait 可睡眠和调度，O(连接数)|
|ss_app_port_reply / collect_try|服务端输入、序号、返回值，或客户端输出、回复指针。过期序号 STALE|均立即，O(连接数)|
|ss_app_start / stop / pause / resume / restart|目标应用 ID，要求显式监督权限，非法转换 STATE，另有操作时 BUSY|提交后触发调度，清理含线程、锁、路由和重装内存代价|
|ss_app_status|目标 ID、状态指针，返回阶段、代数及故障计数|限监督者，立即 O(1)|

## MPU 监督接口

`ss_kernel_fault_read(age, out)` 读取最近第 age 条记录，0 最新，O(1)，仅当前应用或具备监督权的调用者。空槽 EMPTY，非法序号 INVALID，非法输出地址 DENIED。`ss_driver_device_check(device, rights, first, last)` 按当前身份、权限掩码和闭区间查询设备授权，无匹配返回 DENIED，最坏 O(授权数)。查询不授予新访问权。两者仅限线程，不阻塞、不触发调度。

## 周期与预算

在启用时序的映像中，ss_kernel_job_complete() 在本线程周期工作完成后阻塞到下一次释放，非周期或重复完成返回 STATE。ss_kernel_thread_budget(out) 返回本线程与所属应用的剩余额度、耗尽次数、截止期失约、当前窗口相位和累计使用低 32 位。关闭预算时剩余量为 UINT32_MAX。输出须为栈上对齐 SsBudget。两者仅用于线程，接口操作 O(1)，只有完成操作触发调度。

## 外设接口

[ss_driver.h](../sdk/c/include/ss_driver.h) 的首参数均为所授权的设备 ID。只允许线程调用。标量输出使用当前线程栈上的对齐 uint32_t，失败不提交输出。调用在单核异常临界区内串行，默认不主动调度。授权查找为 O(权限数)，有界寄存器轮询另计，详见 [驱动说明](DRIVER_DEVELOPMENT.md)。未授权或无效缓冲区返回 DENIED，未支持的实例/模式返回 UNSUPPORTED，参数错误 INVALID，事务占用 BUSY，轮询超限 TIMEOUT，硬件错误 IO。

|接口后缀（均以 ss_driver_ 开头）|参数和语义|权限与时序|
|---|---|---|
|gpio_read / gpio_write|端口内序号，输出电平指针或写入 0/1|读或写，立即|
|gpio_edge_try|端口、引脚、当前电平输出。取走该引脚的一次 EXTI 事件，多个边沿可能合并|已配置中断且授权读，无事件 WOULD_BLOCK|
|uart_send_try / uart_receive_try|按配置使用 7、8 或 9 位整数，接收使用指针。启用 rx_irq 时从同一接收队列读一个字节|写或读，未就绪 WOULD_BLOCK|
|uart_read_try|设备、当前线程栈上的 SsDriverPacket，取连续接收队列的可用前缀，最多 64 字节。环形 DMA 每次最多 32 字节，idle=1 可提前取短尾包。9 位按小端双字节返回完整数据字|rx_irq=1 或 dma_circular=1，独占读，空返回 WOULD_BLOCK，丢字节后报告 OVERFLOW 或 IO|
|uart_dma_start|端点 0、栈上 SsBusRequest、超时 tick。发送、接收或同时收发，IDLE 可提前完成非空前缀。环形接收时仅提交发送。9 位载荷用小端双字节，长度按字节且须为偶数|DMA 及对应方向。成功取 generation 后通过 bus_poll_try 或 bus_cancel 完成|
|adc_scan_start|设备、超时、输出 generation。按静态顺序采集，可混排片内温度、VBAT、参考和外部输入，bus_poll_try 获取小端 16 位码值|静态通道、触发和 DMA 配置，按通道授权|
|sdram_window|设备、权限位 1 读 2 写、栈上 SsRegion。输入相对偏移和长度，成功将偏移换成映射地址|Standard 平坦内存独占授权，非空并按整字对齐，检查控制器和权限|
|sdram_read_word / sdram_write_word|设备、相对字节偏移、读取结果指针或写入值。每次一个 32 位字|应用线程访问，非 DMA。硬件总线错误可能触发异常|
|usb_control|设备、命令、参数、栈上返回值。连接、轮询事件、复位、地址、配置、暂停、恢复、端点 STALL 和断开|独占读写 0，由连接线程维护会话|
|usb_write_try|设备、IN 地址、栈上 SsDriverPacket。提交一包，允许零长度，通知端点最多 8 字节|未就绪 WOULD_BLOCK，提交不代表主机收到|
|usb_read_try|设备、OUT 地址、容量 0..64、栈上 SsDriverPacket。成功取走一包|容量不足 OVERFLOW 保留包，无包 WOULD_BLOCK|
|rtc_read_try|输出 2000..2099 UTC 的 Unix 秒值|端点 0 读，日历未稳定时重试|
|rtc_set_start|提交设置 Unix 秒值。提交成功后等待 rtc_set_status|端点 0 独占写并显式允许设置，异步|
|rtc_set_status|发起线程查询并取走设置结果|端点 0 独占写，未完成时重试|
|watchdog_status|输出 IWDG_SR 低 3 位或 WWDG_CR 低 8 位|端点 0 读，立即|
|watchdog_refresh_try|请求刷新硬件看门狗，窗口不合适时不得强刷|仅 Standard 的手动刷新，端点 0 独占写|
|spi_start|已配置的软件片选 0..7 或硬件 NSS 0、栈上 SsBusRequest、超时 tick。全双工等长或按半双工方向设置，最多 64 字节，帧按宽度小端存放，成功填写 generation|按当前实例配置及方向授权，单次事务|
|i2c_recover_start|超时、generation 输出。单主机开漏恢复，最多 9 个时钟，按 tick 调用 bus_poll_try 推进|显式启用，端点 0 独占 manage|
|i2c_start|设备、未移位地址。默认 7 位，address_bits=10 使用 0..1023。Rust 的 i2c_start_at 接收 u16。栈上 SsBusRequest、超时 tick。写、读或重复 START 组合，每方向 0..64 字节，至少一字节|分步 I²C，按方向授权，组合要求同条读写授权|
|bus_poll_try|设备、generation、栈上 SsDriverPacket。每次至多推进一个事件，成功返回完整接收前缀|发起线程，未完成 WOULD_BLOCK，超时 TIMEOUT，陈旧代次 STALE|
|bus_cancel|设备、generation。撤销在途事务，已发送字节不可撤回|发起线程，停机未确认返回 BUSY 并隔离|
|bus_frame_start|设备、端点、栈上 SsBusFrameRequest、总超时。返回 generation，只收立即启动|启用 frame_bytes 的 SPI、I²C、UART，按方向及 DMA 校验|
|bus_frame_write|设备、generation、栈上 SsBusFrameWrite。offset 从零连续递增，最后一段启动硬件|发起线程，每次提交 1 到 64 字节|
|bus_frame_read_try|设备、generation、栈上 SsBusFrameReply。WOULD_BLOCK 未完成，OK 后按 offset 和 length 取出，累计至 total 释放|发起线程，纯发送完成返回空段，取消用 bus_cancel|
|spi_transfer / spi_transfer_word|片选号，发送数据，接收指针，单次片选下交换 8/16 位|读写，轮询|
|i2c_read / i2c_write|7 位从机地址，8 位寄存器，读出指针或写入值|按读写方向授权，有界同步|
|can_submit_try|栈上 SsCanFrame、超时 tick 和 ticket 输出。0 选择配置上限，扩展 ID 置位 31，FD 和 BRS 需控制器支持|写，复制 0..64 字节，成功表示提交|
|can_status|ticket 和栈上 SsCanTxStatus 输出。区分发送中、重试、撤销中和终态，终态只消费一次|提交线程，非阻塞|
|can_cancel|按 ticket 请求撤销。发送可能已完成，继续查询终态|提交线程，不等待硬件停机|
|can_read_try|FIFO 号和栈上 SsCanFrame 输出。按实际 ID、帧格式和过滤器读取|读，无帧 WOULD_BLOCK|
|can_diagnostics|栈上 SsCanDiagnostics 输出，含控制器错误、邮箱及隔离状态|当前设备所有者，立即|
|can_recover|按配置尝试重启控制器，不能确认安全时保留隔离|端点 0 reset，仅限所有者|
|can_send / can_receive_try|11 位 ID 和四字节数据或指针|写或读，邮箱占用或未匹配 WOULD_BLOCK|
|timer_configure|设备 ID、周期微秒数，2 到配置上限。仅内部比较，运行中 BUSY|独占 configure，端点 0，更新时有界轮询|
|timer_run|设备 ID、0 停止或 1 重新开始。重复相同状态不重计。超出 0 和 1 返回 INVALID|独占 manage，端点 0，启动时有界轮询|
|timer_reset|设备 ID，停表并恢复配置周期、清零脉宽和状态|独占 reset，端点 0，有界轮询|
|timer_query|设备 ID、SsTimerField、u32 输出。读取周期、脉宽、运行、比较或回绕标志|内部比较，read 端点 0，立即|
|timer_capture_try|通道 1..4 和锁存计数指针，按计时器配置采集|对应通道读，无新捕获时返回 WOULD_BLOCK|
|timer_read / pwm_write|计数指针或通道和脉宽（µs）|读或写，立即|
|dac_write_pair|同一 DAC 的通道 1、2，两个 12 位原始值。双通道保持寄存器单次写入|需同时启用并授权两个通道。模拟建立时间取决于器件与负载|
|uart_lin_send_break_try / uart_lin_take_break_try|启用 LIN 的 USART，发出间隔或领取检测标志|按方向授权，无空位或无事件返回 WOULD_BLOCK|
|dma2d_start|H743 专用 RGB565 缓冲区。栈上 SsDma2dRequest，首次完整填充，支持无交叠复制、单行上传 1..24 像素或读取 1..32 像素|端点 0 独占读写和 DMA，通过 bus_poll_try 或 bus_cancel 完成。取消及重新授权后必须重新完整填充|
|uart_irq_start|独占串口 event_irq=1，端点 0，TX 与最大 RX 合计 1..64 字节，9 位用小端双字节|按方向读写授权，完成需发完最后一帧且收齐请求或在 idle=1 时收到非空前缀及 IDLE。通过 bus_poll 和 bus_cancel 管理票据|
|uart_tx_complete_try|查询发送器 TC，适用于 RS485 等需要区分数据写入和帧结束的模式|write。未完成返回 WOULD_BLOCK，完成不代表对端收到|
|adc_read / dac_write|通道，读出或写入原始 12 位值|Protected 或 stepped=1 时 ADC 首次及未就绪返回 WOULD_BLOCK，同线程同通道重试。其余 ADC 同步，DAC 写立即|
|lptim_start|设备、分频后周期数 2..65536（0 使用配置值）、标志位和有限租期 tick|独占读写。位 0 周期，位 1 使用线程通知。每设备每 tick 至多一次启动|
|lptim_sample|设备、栈上 SsLptimSample，含输入频率、分频、最短周期、默认计数和状态|不消费事件。异步计数连续采样不一致时返回 WOULD_BLOCK|
|lptim_take|设备、栈上事件数，读取并清空本线程累计到期事件|无事件返回 WOULD_BLOCK，到期或失败返回终态，周期模式成功后继续|
|lptim_cancel|发起线程的设备|仅停止对应 LPTIM，撤销待取事件。通知位只是提示，可能已经置位|
|flash_layout|栈上 SsFlashLayout，返回绝对首址、字节数、擦除与编程单位、是否分 Bank|Standard 片内数据区独占读写，返回静态规划，执行操作时另查硬件状态|
|flash_data_read|绝对地址、栈上输出字，4 字节对齐|限定数据区，事务期间返回 BUSY|
|flash_erase_start|对齐的绝对起始地址，提交一个完整擦除单元|明确划分的数据区。成功提交后必须轮询完成|
|flash_program_start|绝对地址、调用栈上的字数组、32 位字数。F1 用一个零扩展半字，F4 一个字，G4 两个字，H7 八个字|只提交一个擦后编程单元。拒绝未擦除或全 1 数据|
|flash_complete_try|原线程领取。控制器未完成或擦除回读尚未结束时返回 WOULD_BLOCK|成功表示命令结束且回读匹配。超时、读回不一致或在途撤销后隔离，不保证回滚|
|flash_read|物理字节地址，值指针，4 字节整体须在授权范围内|读，立即|
|qspi_identify|索引 0 返回 JEDEC ID，1 到 64 读 SFDP 小端字。适用于有完整 Bank 1 引脚的 G4/H7 Standard QUADSPI，输出为对齐 u32|read，按索引授权，有界轮询|
|fdcan_send_try|11 位 ID、当前栈数据指针与合法 FD 长度。提交到发送队列，满时 WOULD_BLOCK|write，立即，复制至多 64 B|
|fdcan_receive_try|11 位 ID、栈上 SsCanFdPayload 输出，必须匹配 rx_id。无匹配帧 WOULD_BLOCK|read，立即，复制至多 64 B|
|sdio_command|命令号，参数，短响应指针|仅识别模式，读写，轮询|
|nor_try|具名 QUADSPI 所有者按字节地址推进 READ、PROGRAM 或 ERASE。数据地址 32 字节对齐，擦除 4 KiB 对齐。Rust 使用 Device::nor_try 和 NorAction|PROGRAM 启动和 READ 轮询提供栈上 32 字节，其他阶段传 NULL 和 0。不自动擦除。G4 两段传输完成后才确认，设备隔离后无法再次提交|
|card_try|仅具名 SD 所有者。起始扇区、块数 1 到 max_blocks，最大 4。READ 或 PROGRAM 配合 POLL、CANCEL。Rust 使用 Device::card_try 和 CardAction|编程起始和读轮询提供栈上 512 × 块数字节，其余传 NULL。每步匹配原请求，WOULD_BLOCK 需推进，超时或无法确认停止时可能隔离|
|media_try|仅具名介质所有者，READ、PROGRAM 或 ERASE，轮询加 POLL，撤销加 CANCEL。SD 按 512 字节扇区号，NOR 按 32 字节对齐的字节地址，擦除按 4 KiB 对齐|独占授权和范围，默认分步 PIO，H743 具名卡可选内部 DMA。编程起始及读轮询仅接受有效栈块，其他步骤传 NULL。WOULD_BLOCK 后必须推进或撤销，隔离后拒绝再用|
|sd_read_try|设备、扇区号、当前线程栈内 512 字节输出。WOULD_BLOCK 时用原扇区继续，只有成功才写回整个块|read_blocks=1，独占只读，2 秒节拍超时|
|uart_transmit_async|当前栈的字节数组、长度 1..64、有限超时 tick|DMA + 写，复制后返回，完成或超时可触发调度|
|uart_completion_try|先复核设备写和 DMA 授权，未授权 DENIED。取走本线程本设备最近一次异步结果，未完成 BUSY，无结果 EMPTY|仅发起者，立即|

[无外部引脚的定时器控制](TIMER_CONTROL.md)说明了暂停和复位语义、配置上限、更新超时及权限。板级参考均使用内部比较，不产生外部脉冲。

[分步总线与连续接收](STEPPED_IO.md)说明配置、接线及使用限制。分步模式下旧 SPI、I²C 同步调用对相应设备返回 UNSUPPORTED。每笔分步事务要求 1 到 tick_hz 个 tick 的超时，应用负责及时轮询。

[设备等待点](DRIVER_TIMING.md)说明 ADC 超时回执、定时器锁存与 DMA 停止条件。DMA 每设备同一时刻仅允许一个在途事务。结果按线程保留，发起线程取走结果后可再次发起，配置 notify 的线程还收到 bit31。线程退出清理自己的事务，暂停保存结果，停止或重启整应用才清理其全部事务。无法确认硬件停机时隔离缓冲区并拒绝复用。完成指 DMA 读完缓冲区，串口移位寄存器仍可能在发送。

## 系统服务

[ss_service.h](../sdk/c/include/ss_service.h) 使用公共 SsResult，均仅限线程上下文。除执行一条自定义 Shell 命令或申请生命周期操作外不等待、不主动调度。SVC 输出参数为当前线程栈上的对齐对象，越界返回 DENIED。普通应用处理函数不可传入内核。禁用子系统时不生成相应 SVC 入口。

|ss_service_ 后缀|参数、行为与权限|复杂度和主要错误|
|---|---|---|
|debug_publish|仅 Standard 的指定控制台。发布只读线程、预算、应用与可见故障快照。未授权 DENIED|不阻塞，按线程数、应用数及故障容量扫描，屏蔽可屏蔽中断|
|shell_execute|以 NUL 结尾的命令，输出和容量，限控制台应用。最多 111 字节，三词，输出保证以 NUL 结尾。自定义命令按 1 tick 等待回复|遍历静态表加输出长度，可能等待至 COMMAND_TTL。INVALID、OVERFLOW、TIMEOUT、CANCELLED|
|shell_query|控制台查询应用、线程、预算、总线、时间、工作队列、日志、追踪或看门狗，返回 8 个 u32，未使用位置零|工作队列 O(单应用槽数 ≤16)，其余 O(1)，INVALID、UNSUPPORTED 或 DENIED|
|shell_control|仅控制台，目标 ID、动作。双向授权，接受后触发 PendSV|O(1) 提交，拒绝 DENIED，非法阶段 STATE，已有操作 BUSY|
|log_write / log_read / log_level_set|1..5 级、事件码、值。按应用独立 8 条，读取自身或控制台按应用查询，age=0 最新。控制台调整级别 0..5，0 静默|写读 O(1)，设置 O(应用数)。空 EMPTY，非法级别 INVALID|
|trace_enable / trace_read|仅控制台，开关 0/1 或 age 和记录指针，保留 32 次切换。source 为前一线程，value 为下一线程，空闲线程编号为线程总数|O(1)，非法开关 INVALID，空 EMPTY|
|work_submit / work_signal / work_cancel / work_take_try|本应用键、延迟、周期、事件掩码。掩码非零时延迟和周期必须为 0。位合并，周期累计错过次数，轮转领取。取消按键，取回 SsWork 后由调用者处理|O(每应用槽数)，重复 BUSY、满 FULL、无工作 EMPTY|
|watchdog_feed / watchdog_status|被监督者喂本应用软件看门狗。当前应用读自身告警位，控制台读取全部。只在 Running 消耗，超期保持到重启|O(1)，未配置 DENIED，迟到 EXPIRED|
|parameter_get / parameter_set|本应用的参数 ID 和读出指针或 u32 新值，闭区间校验，重启恢复初值|O(1)，越界 INVALID，跨应用 DENIED|
|command_submit_try / command_collect_try|控制台提交命令序号和可选 u32，返回票据。凭票取 SsResponse，含处理状态和值|O(1)，单在途 BUSY，无回复 WOULD_BLOCK，停止 STATE，旧票 STALE|
|command_take_try / command_reply|归属应用领取 SsCommand，凭票据回复状态和值。配置生成普通 ss_service_应用名_dispatch_try() 调用业务处理函数|传输 O(1)，分发上界为命令数加处理函数。空 EMPTY，过期 STALE，越权 DENIED|
|fs_read|控制台只读文件名、偏移、输出、精确字节数。文件编入该应用 ROM，非系统调用|O(目录项数 + 文件长度)，不存在 EMPTY，跨界 OVERFLOW|

日志与切换记录用覆盖计数标明丢失。命令超时只作废回执，不能撤回已执行的外设操作。统计中的 sampled_peak 是切换和 SVC 时采样到的已用栈字节，可能低于真实峰值。CPU ticks 由节拍采样，含部分内核时间。

控制台可用以下命令读取状态。对应 C 接口为 `ss_service_shell_query`，Rust 为 `service::shell_query`。查询不领取工作、不清除日志、不重置看门狗。只有开启对应服务时才生成命令。按应用查询时使用应用索引，追踪的索引必须为 0。

|Shell|C 查询枚举|从第 0 项起的字段|
|---|---|---|
|`work status sensor`|SS_QUERY_WORK|总槽数、占用数、现在可领取的槽数、周期槽数、事件槽数。积压同一周期任务仍只算一个就绪槽|
|`log status sensor`|SS_QUERY_LOG|容量、有效记录数、累计覆盖数、当前日志级别|
|`trace status`|SS_QUERY_TRACE|容量、有效记录数、累计覆盖数、追踪开关|
|`watchdog status sensor`|SS_QUERY_WATCHDOG|是否监控、周期、剩余 tick、是否已告警。未监控时四项为零|

`watchdog status` 不带应用名称时仍显示全部告警位。分次查询可能跨越调度或时钟节拍，每个快照只对应一次 SVC。

### 异步文件与诊断库

[文件请求](../sdk/c/include/ss_storage.h)和[诊断流](../sdk/c/include/ss_diagnostics.h)是参与应用内的可选 C 库。它们在调用线程中使用已授权的定长端口，复用原有 IPC。按应用和服务配置链接。[Rust 存储客户端](../sdk/rust/src/storage.rs)提供提交、撤销、收取、工作线程推进、统计、原生介质适配及诊断提交。兼容单实例和具名实例使用不同的生成配置，见[存储指南](STORAGE.md)及[服务指南](SERVICE_GUIDE.md)。

|ss_service_ 后缀|参数、行为与权限|工作量和主要结果|
|---|---|---|
|storage_open|每客户端一个 SsStorageClient，按生成的 SsStorageLink 在启动或重置时初始化。等待下个 tick 后再提交|O(1)，端口冲突、超时范围或权限字段错误返回 INVALID|
|storage_submit_try|按文件号和偏移提交一次，长度 1–32 字节，每客户端只允许一笔在途。写入按链路授权|最多一次队列发送。WAIT、BUSY、FULL、DENIED 或 INVALID。票据耗尽返回 STATE|
|storage_collect_try|尝试取一份应答。核对票号、时间、文件、偏移、长度与版本，只有 OK 写回结果。超时不撤销已经发生的写入|最多一次读取。WAIT 或 STALE 保留本次等待，TIMEOUT 结束请求，介质与权限错误原样报告或归为 IO|
|storage_cancel_try|提交当前票据的撤销请求。只有收到 CANCELLED 才确认服务端已撤销|一次非阻塞发送。已完成的写入无法撤回，队列满需稍后重试|
|storage_advance_try|检查当前请求、撤销和超时，推进 SsStorageWorker。阶段为 BEGIN、POLL、ABORT。仅由工作线程调用|每次最多一个介质步骤。无法确认静止时隔离。WAIT 后应让出 CPU|
|storage_memory_step|把 RAM 或只读卷作为分步回调，不能保存传入的指针|无异步硬件引用。最多拷贝 32 字节|
|store_buffer|具名实例所有者的私有工作缓冲，按配置静态分配|只允许专用线程使用，返回指针而非状态。不能跨应用共享|
|store_advance_try|在具名实例中处理一个步骤。固定单个后端，保持其状态，禁止重入|客户端轮转、记录按优先级选择。满时不重复介质动作，撤销失败后隔离|
|store_stats|所有者按路由文件号读取写入、过期、无效、丢失、部分写、错误和序号统计|线性搜索静态路由表。统计只代表本代应用的观察|
|usb_cdc_run|Standard 独占 USB 的应用库，输入设备、VID、PID、回调、上下文。每个 tick 最多收发各一包，回调在应用线程执行|STOP 后断开。仅 TX_READY 时可返回 SEND，拒绝超过 64 字节，实际轮询间隔含调度等待|
|media_step|具名所有者的原生文件区间适配。映射表最多 32 项。文件范围不能重叠，操作不跨块|单次一个设备步骤，分步读回校验，不自动擦除 NOR。时间和写入原子性另验|
|storage_serve_try|存储所有者单线程维护每条链路。核对请求和写权限，最多调用一次 transfer。回调在该线程内完成，需要自行限制耗时|待发回复优先。FULL 只重试应答，避免重复 I/O。返回 OK 表示应答已提交，介质结果在回复内|
|storage_memory|在 SsStorageVolume 中按编号定位 RAM 或只读 ROM，文件范围内最多 32 字节。读到 output，写从 op 取数据|线性于块长。不存在 NOT_FOUND，跨界 INVALID，写 ROM 返回 DENIED|
|diagnostics_submit_try|指定日志、二进制或故障通道及每线程独立的饱和计数器。复制 0–48 字节并尝试入队，持久化交给接收端|最多一次发送。FULL 累加 dropped_full，非法或不可用分别返回 INVALID、UNAVAILABLE|
|diagnostics_take_try|尝试领取一个 SsDiagnosticRecord 和 SsRecordInfo，核对版本、通道及长度。只有 OK 更新输出|最多一次读取。EMPTY、EXPIRED、INVALID 或 UNAVAILABLE|

除返回指针的 `store_buffer` 与返回 `SsResult` 的驱动入口外，存储服务函数使用 `SsStorageResult`，诊断函数使用 `SsDiagnosticResult`。表中简写分别加 `SS_STORAGE_` 或 `SS_DIAGNOSTIC_`。记录的排队时间计入超时，后端执行所需时间和对介质的真实影响由所有者约束。合成故障记录不能代替内核异常现场。

## CAN FD

具备 FDCAN1 且 init 为 1 的工程提供 ss_driver_fdcan_send_try 和 ss_driver_fdcan_receive_try，Rust 对应 Device::fdcan_send 和 Device::fdcan_receive。仅允许线程上下文。11 位标准 ID 同时受应用 read/write 授权区间约束。settings.rx_id 默认为 0x123，硬件使用单个精确 ID 过滤器，默认内部回环。若要外部总线，需显式设置 external = 1 并指定全部引脚。旧工程默认名义速率 500 kbit/s、单次发送。可通过[原生驱动配置](STM32_DRIVERS.md)显式选择位时序、过滤器、硬件自动重发及有界重试。需要 BRS、扩展 ID 或发送终态时请使用 `can_submit_try` 及 `can_status`。

发送数据为当前栈中的连续字节，长度允许 0 至 8、12、16、20、24、32、48 和 64，不自动补长。接收参数为四字节对齐的栈内 SsCanFdPayload，含 u32 长度及 64 个字节。同步复制后不保留调用者指针。发送成功表示已提交硬件队列，不代表远端确认。无匹配待收帧或队列满时返回 SS_WOULD_BLOCK。错误 ID 或帧类型不会取走队首，应用必须按约定接收。传统 can_send 与 can_receive_try 继续处理四字节经典 CAN 帧。仅在固件包含该外设时链接 CAN FD 入口。

## 只读调试快照

当 `[services]` 中指定了 Shell 所属应用并开启 `debug_snapshot = true`，这个应用可以调用 C 接口 `ss_service_debug_publish()` 或 Rust 接口 `ss::service::debug_publish()`。其他应用收到 `SS_DENIED`。该调用将线程、预算、应用状态和可见的故障记录发布到内核固定缓冲区。调用者不能指定内存地址或改变发布范围。一次调用期间会屏蔽可屏蔽中断，请限制发布频率。条件和读取方法见 [调试快照](INSPECTION.md)。

注册包的所属应用还会生成 `ss_drivers.h`，提供内联入口 `ss_driver_package_init()`。Rust 对应 `drivers_initialize()`，返回 `ss::Result<()>`。两者均由应用线程显式调用，按依赖顺序执行，第一个错误会阻止后续初始化。没有自动重试或自动回滚。见[驱动包](DRIVER_PACKAGES.md)。

## Rust 使用边界

Rust SDK 包装公共操作，部分仅供 C 适配器或应用库使用的入口没有直接 Rust 方法。[索引](API_INDEX.md)从签名和调用关系生成。所用接口、架构和配置仍须匹配，缺少对应功能的镜像可能没有链接符号。工程生成的命令分发助手仍以工程配置为准。

- [动态资源](../examples/rust_dynamic)使用 `ss::dynamic`。`Allocation::bytes_mut` 只暴露请求的长度，在借用期间不能归还。`release` 成功后再访问会返回 `STALE`。`Drop` 尝试释放，调用 `ss::exit` 前应先离开相关作用域。动态线程和 IPC 票据可复制，`destroy` 使其他副本失效。票据不是资源本身，丢弃票据不会销毁资源。`Object::apply_try` 不等待。
- [混合控制台](../examples/rust_console)使用 `ss::app` 查询状态并提交生命周期请求。被接受的操作由调度器应用，应核对状态和代数。`service::shell_execute` 以 `CStr` 为输入，返回值借用输出缓冲区。`command_collect_try` 成功只表示已取回响应，处理结果还需检查 `status`。文件读取要求完整范围有效。
- `Device::check` 适用于 MPU 镜像，查询结果不替代每次实际操作的授权。异步串口发送在调用栈上增加 64 B 中转区，内核同步复制后再启动 DMA，返回后原缓冲区可以复用。只允许 1 至 64 B。提交被接受不等于传输完成，调用 `completion_try` 取结果。
- `ss::fault` 读取允许查看的故障记录。`age=0` 选择最新一项。应用状态和异常寄存器保留数值字段，避免把未知的返回值解释成无效的 Rust 枚举。

`python tests/host/rust_sdk.py` 编译正反例检查移动、析构、独占借用和响应生命周期。C 与 Rust 在同一应用内须共同遵守地址有效性、所有权和栈约束。该检查不覆盖不安全代码和任意外部 C 调用。
