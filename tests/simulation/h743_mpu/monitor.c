#include "ss_kernel.h"
#include "ss_app.h"
#include "ss_protection.h"

_Noreturn void ss_arch_simulation_end(uint32_t result);

static volatile uint32_t cookie = 0x53484D37u;

void Monitor_Run(void)
{
    uint32_t seen = 0u;
    if ((uintptr_t)&cookie != 0x2007E000u || ss_kernel_time_sleep(50u) != SS_OK)
    {
        ss_arch_simulation_end(1u);
    }
    for (uint32_t i = 0u; i < 3u; i++)
    {
        SsFault f;
        SsAppStatus state;
        if (ss_kernel_fault_read(i, &f) != SS_OK || f.kind != 4u ||
            f.app < 1u || f.app > 3u || f.pc == 0u ||
            ss_app_status((SsId)f.app, &state) != SS_OK ||
            state.phase != SS_APP_STOPPED || state.faults != 1u)
        {
            ss_arch_simulation_end(2u + i);
        }
        if (f.app == 3u)
        {
            if ((f.status & 1u) == 0u || f.pc < 0x20078000u || f.pc >= 0x2007A000u)
            {
                ss_arch_simulation_end(5u);
            }
        }
        else
        {
            uint32_t address = f.app == 1u ? 0x20000000u : (uint32_t)(uintptr_t)&cookie;
            if ((f.status & 0x82u) != 0x82u || f.address != address)
            {
                ss_arch_simulation_end(6u + i);
            }
        }
        seen |= 1u << f.app;
    }
    ss_arch_simulation_end(seen == 14u && cookie == 0x53484D37u ? 0u : 9u);
}
