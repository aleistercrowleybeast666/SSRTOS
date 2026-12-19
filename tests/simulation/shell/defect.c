#include <stdint.h>
_Noreturn void ss_arch_simulation_end(uint32_t result);
void Defect_Run(void)
{
    (void)*(volatile uint32_t *)0x20000000u;
    ss_arch_simulation_end(59);
}
