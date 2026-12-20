# Rust 控制台与 C 采样应用

```powershell
ss build examples/rust_console
ss verify examples/rust_console
python tests/simulation/uart_shell.py --rust
ss test examples/rust_console
ss verify examples/rust_console --simulation
```

普通镜像由 Rust 线程通过参考板 USART2 收发 ASCII 命令，PA2 为 TX，PA3 为 RX，115200 8N1。测试脚本在 QEMU 的串口后端运行普通镜像，无需实板。仿真自检镜像直接调用 SDK。两者都使用 MPU 和内核的权限检查。

```text
ss> sensor status
value=2
ss> sensor scale 7
value=7
ss> app restart sensor
accepted
ss> sensor status
value=2
```

`console.rs` 接收一整行才执行。非法字节或超长时丢弃整行，换行后重新接收。`sensor.c` 在自己的线程处理请求和参数，参数不跨重启保存。可通过 `help` 查看可用命令。管理命令只适合已授权的本地调试环境。模板启用了 `shell_admin` 和对 sensor 的控制权，投产前按需关闭。

`ss test` 还会核对设备权限、只读文件、无故障时的空记录、日志等级、跟踪、异步响应、应用代数和重启后的参数。拿到响应时还要检查 `Response.status`，它表示 C 处理函数的执行结果。仿真检查不等同于实体引脚或外部收发器验证。
