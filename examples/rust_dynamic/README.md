# Rust 动态工作线程

```powershell
ss new D:\Projects\Frames rust_dynamic
ss build D:\Projects\Frames
ss verify D:\Projects\Frames
ss test D:\Projects\Frames
ss verify D:\Projects\Frames --simulation
```

参考芯片 STM32F407VGT6，只使用内部时钟，没有输出引脚。在 `system.toml` 中预留一个动态线程、四个对象、64 字节堆和一个分配记录。`Pipeline_Run` 每轮向动态队列写八个数，通过静态队列传递队列票据，随后创建工作线程。高优先级线程申请 17 字节，检查初值为零，从队列读取并求和，然后通知主线程。第 n 轮的预期结果是 8n + 28。

主线程检查重复销毁、额度用尽、持锁时销毁、周期定时器和复用后清零。第 32 轮结束时，仿真退出并上报结果，普通固件进入长间隔休眠。仿真返回码 1 表示工作线程错误，2 表示入口白名单错误，101 至 132 对应失败轮次。

`Allocation` 借用遵从 Rust 独占规则，正常离开作用域会尝试归还。若必须知道归还结果，主动调用 `release`。`ss::exit()` 和强制终止不会运行栈上析构函数，先结束持有资源的作用域。同应用内的 C 代码须尊重 Rust 资源的生命周期。这个 Standard 示例未启用 MPU。
