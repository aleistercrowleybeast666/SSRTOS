#ifndef __MIX_H
#define __MIX_H

#include "ss_kernel.h"
#include "ss_test.h"

static _Noreturn void Mix_Fail(uint32_t reason)
{
#if SS_SIMULATION
    ss_arch_simulation_end(reason);
#else
    (void)reason;
    for (;;) { (void)ss_kernel_job_complete(); }
#endif
}

/* Both fixture apps have 16 KiB RAM, one descending 8 KiB stack and a
 * 32-byte no-access guard. Sample only currently painted low words. */
static uint32_t Mix_StackFree(void)
{
    extern unsigned char __ds, __be;
    const uintptr_t base = (uintptr_t)&__ds;
    const uintptr_t bottom = base + 8192u;
    if ((base & 16383u) != 0u || (uintptr_t)&__be > bottom) { Mix_Fail(18u); }
    uintptr_t ptr = bottom + 32u;
    const uintptr_t limit = bottom + 8192u;
    while (ptr < limit && *(volatile const uint32_t *)ptr == 0xa5a5a5a5u)
    {
        ptr += 4u;
    }
    return (uint32_t)(ptr - bottom - 32u);
}
#endif
