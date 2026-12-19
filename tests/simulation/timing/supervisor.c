#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
_Noreturn void ss_arch_simulation_end(uint32_t result);

void supervisor_main(void)
{
    SsAppStatus s;
    SsFault fault;
    SsSample sample;
    SsBudget budget;
    uint32_t seen = 0;
    if (ss_app_status(SS_APP_STOP, &s) != SS_OK || s.phase != SS_APP_STOPPED)
    {
        ss_arch_simulation_end(1);
    }
    if (ss_app_status(SS_APP_RESET, &s) != SS_OK || s.generation != 2)
    {
        ss_arch_simulation_end(2);
    }
    for (unsigned i = 0; i < 5; ++i)
    {
        if (ss_kernel_fault_read(i, &fault) != SS_OK || fault.pc == 0 ||
            fault.kind < 0x80u || fault.kind > 0x81u)
        {
            ss_arch_simulation_end(3);
        }
        if (fault.app == SS_APP_SPIN)
        {
            seen |= 1u << (fault.kind - 0x80u);
        }
    }
    if (seen != 3 || ss_kernel_job_complete() != SS_OK)
    {
        ss_arch_simulation_end(4);
    }
    if (ss_kernel_thread_budget(&budget) != SS_OK || budget.frame_phase < 240 ||
        budget.frame_phase >= 300 || budget.missed_deadlines != 0)
    {
        ss_arch_simulation_end(5);
    }
    if (ss_app_port_read_try(SS_PORT_RESUMED, &sample) != SS_OK || sample.value != 0x41ae37u)
    {
        ss_arch_simulation_end(6);
    }
    if (ss_app_port_read_try(SS_PORT_RETRIED, &sample) != SS_OK || sample.value != 2)
    {
        ss_arch_simulation_end(7);
    }
    if (ss_app_status(SS_APP_RESET, &s) != SS_OK || s.generation != 3)
    {
        ss_arch_simulation_end(8);
    }
    ss_arch_simulation_end(0);
}
