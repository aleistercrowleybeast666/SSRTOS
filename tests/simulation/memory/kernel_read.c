/* Deliberate fault, simulation only. */
#include <stdint.h>
_Noreturn void ss_arch_simulation_end(uint32_t result);
void kernel_read_main(void)
{
    (void)*(volatile uint32_t *)0x20000000u;
    ss_arch_simulation_end(30);
}
