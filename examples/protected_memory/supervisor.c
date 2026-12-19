#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"

void Supervisor_Run(void)
{
#if SS_SIMULATION
    uint32_t seen = 0u;
    for (uint32_t age = 0u; age < 4u; ++age)
    {
        SsFault f;
        SsAppStatus app;
        if (ss_kernel_fault_read(age, &f) != SS_OK || f.app > SS_APP_STACK ||
            ss_app_status((SsId)f.app, &app) != SS_OK ||
            app.phase != SS_APP_STOPPED || app.faults != 1u || f.generation != 1u)
        {
            ss_arch_simulation_end(10u + age);
        }
        if (f.app == SS_APP_BOUNDS)
        {
            if (f.kind != 6u || (f.status & (1u << 16)) == 0u || f.pc == 0u)
            {
                ss_arch_simulation_end(20u);
            }
        }
        else if (f.app == SS_APP_STACK)
        {
            /* An incomplete exception frame has no trusted stacked PC. */
            if (f.kind != 4u || (f.status & 0x12u) == 0u ||
                f.sp < 0x20013000u - 128u || f.sp >= 0x20013000u + 128u)
            {
                ss_arch_simulation_end(21u);
            }
        }
        else
        {
            const uint32_t address = f.app == SS_APP_PEER_READ ? 0x2001c000u : 0x20000000u;
            if (f.kind != 4u || f.address != address || (f.status & 2u) == 0u || f.pc == 0u)
            {
                ss_arch_simulation_end(22u);
            }
        }
        seen |= 1u << f.app;
    }
    if (seen != 15u)
    {
        ss_arch_simulation_end(23u);
    }
    SsSample beat;
    if (ss_app_port_read_try(SS_PORT_BEAT, &beat) != SS_OK ||
        beat.value != 1u || beat.generation != 1u ||
        ss_kernel_job_complete() != SS_OK ||
        ss_app_port_read_try(SS_PORT_BEAT, &beat) != SS_OK ||
        beat.value != 2u || beat.generation != 1u)
    {
        ss_arch_simulation_end(60u);
    }
    ss_arch_simulation_end(0u);
#else
    for (;;)
    {
        SsSample beat;
        if (ss_app_port_read_try(SS_PORT_BEAT, &beat) != SS_OK ||
            beat.generation != 1u || ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
#endif
}
