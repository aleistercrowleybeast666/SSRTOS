#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"

void Supervisor_Run(void)
{
#if SS_SIMULATION
    SsFault f;
    SsAppStatus app;
    if (ss_kernel_fault_read(0u, &f) != SS_OK ||
        f.kind != 4u || (f.status & 2u) == 0u || f.address != 0x40000024u ||
        f.app != SS_APP_UNTRUSTED || f.pc == 0u ||
        ss_app_status(SS_APP_UNTRUSTED, &app) != SS_OK ||
        app.phase != SS_APP_STOPPED || app.faults != 1u)
    {
        ss_arch_simulation_end(4u);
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
