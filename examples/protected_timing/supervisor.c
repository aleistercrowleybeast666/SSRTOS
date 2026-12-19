#include "job.h"
#include "ss_protection.h"

void Supervisor_Run(void)
{
#if SS_SIMULATION
    SsAppStatus status;
    SsFault fault;
    SsSample value;
    SsBudget budget;
    uint32_t seen = 0u;
    if (ss_app_status(SS_APP_STOP, &status) != SS_OK ||
        status.phase != SS_APP_STOPPED || status.faults != 1u ||
        ss_app_status(SS_APP_RESET, &status) != SS_OK || status.generation != 2u)
    {
        ss_arch_simulation_end(4u);
    }
    /* Software budget records are separate from CPU fault exceptions. */
    for (uint32_t i = 0u; i < 5u; ++i)
    {
        if (ss_kernel_fault_read(i, &fault) != SS_OK || fault.pc == 0u ||
            fault.kind < 0x80u || fault.kind > 0x81u)
        {
            ss_arch_simulation_end(5u);
        }
        if (fault.app == SS_APP_SPIN)
        {
            seen |= 1u << (fault.kind - 0x80u);
        }
    }
    if (seen != 3u || ss_kernel_job_complete() != SS_OK ||
        ss_kernel_thread_budget(&budget) != SS_OK ||
        budget.frame_phase < 240u || budget.frame_phase >= 300u ||
        budget.missed_deadlines != 0u)
    {
        ss_arch_simulation_end(6u);
    }
    if (ss_app_port_read_try(SS_PORT_RESUMED, &value) != SS_OK ||
        value.value != 0x41ae37u || value.generation != 1u ||
        ss_app_port_read_try(SS_PORT_RETRIED, &value) != SS_OK ||
        value.value != 2u || value.generation != 1u)
    {
        ss_arch_simulation_end(7u);
    }
    if (ss_app_status(SS_APP_RESET, &status) != SS_OK || status.generation != 3u ||
        ss_kernel_job_complete() != SS_OK ||
        ss_app_status(SS_APP_RESET, &status) != SS_OK ||
        status.generation != 3u || status.phase != SS_APP_STOPPED || status.faults != 3u)
    {
        ss_arch_simulation_end(8u);
    }
    ss_arch_simulation_end(0u);
#else
    Job_RunPeriodic();
#endif
}
