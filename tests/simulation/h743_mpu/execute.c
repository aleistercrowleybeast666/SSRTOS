/* Cortex-M7 proxy only. The monitor must observe a MemManage exception. */
#include <stdint.h>

_Noreturn void ss_arch_simulation_end(uint32_t result);

void Execute_Run(void)
{
    /* Thumb BX LR. Its address is inside our own execute-never stack. */
    volatile uint16_t opcode = 0x4770u;
    uintptr_t ram = (uintptr_t)&opcode | 1u;
    __asm__ volatile("blx %0" : : "r"(ram) : "lr", "memory");
    ss_arch_simulation_end(13u);
}
