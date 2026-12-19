/* Deliberate fault, simulation only. */
#include <stdint.h>
_Noreturn void ss_arch_simulation_end(uint32_t result);
void guard_write_main(void)
{
    *(volatile uint32_t *)0x20017800u = 0u;
    ss_arch_simulation_end(33);
}
