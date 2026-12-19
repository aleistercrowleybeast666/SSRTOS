/* Cortex-M7 proxy only. The monitor must observe a MemManage exception. */
#include <stdint.h>

_Noreturn void ss_arch_simulation_end(uint32_t result);

void Kernel_Run(void)
{
    (void)*(volatile uint32_t *)0x20000000u;
    ss_arch_simulation_end(11u);
}
