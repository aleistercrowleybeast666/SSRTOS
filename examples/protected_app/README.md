# Protected starter

This pin-free project has one periodic C application, a static window, enforced permissions, an MPU and a stop-on-fault policy. It does not inject faults or manipulate external hardware. Replace the example budgets with measured and reviewed application costs before deployment.

Run `ss assess .`, `ss build .`, `ss verify .`. When starting from CubeMX, choose `ss new Demo protected_app --ioc board.ioc --enable USART2 --owner client --preview` and review the pin, clock and authorization proposal. Standard-only ports cannot use this template.
