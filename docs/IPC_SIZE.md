# 应用内 IPC 的裁剪检查

STM32F407VET6 配置，QEMU 使用 F405 代理。以下是仿真映像的实际编译结果，包括自检程序和仿真入口。使用尺寸优化和 LTO，单一 C 线程的应用栈为 1536 B。

每一行都检查了应有和不应有的 ABI 符号、运行状态、载荷和等待源数量。空集由 Minimal 单独覆盖。WaitSet 单独使用或仅配合互斥锁时没有可读源，余下 253 种组合全部执行。测试中队列深度 2，流 2 B，消息 5 B，池中有一个 4 B 的块。

|组合|已编程 Flash|总 RAM|内核 IPC|块载荷|等待源个数|
|---|---:|---:|---:|---:|---:|
|Semaphore|3248|6032|4|0|0|
|Mutex|3756|6040|8|0|0|
|Queue|3636|6056|16|0|0|
|Event|3420|6032|4|0|0|
|Stream|4520|6048|12|0|0|
|Message|4808|6056|16|0|0|
|Pool|3940|6064|20|4|0|
|Semaphore + WaitSet|3856|6040|4|0|1|
|WaitSet + Pool|5244|6064|20|4|1|
|Semaphore + Mutex + Queue + Event + Stream + Message|7192|6096|56|0|0|
|Semaphore + Mutex + Queue + Event + Stream + Message + WaitSet|8072|6096|56|0|5|
|Semaphore + Mutex + Queue + Event + Stream + Message + Pool|8748|6120|76|4|0|
|全部八类|9772|6120|76|4|6|

单位为字节。内核 IPC 包含队列和环形缓冲的载荷及块池控制信息。池数据位于应用可写存储内。后两项内存已经计入总 RAM，不可再相加。不同组执行的自检逻辑不同，Flash 差值不足以代表单个系统调用的独立成本。

[全部输入组合和结果](../tests/performance/results/ipc-combinations.json)

复现时在已设置工具路径的仓库根目录运行。

```powershell
python tests/host/ipc_matrix.py --all --jobs 2 --output tests/performance/results/ipc-combinations.json
python tests/performance/ipc_report.py --check
```
