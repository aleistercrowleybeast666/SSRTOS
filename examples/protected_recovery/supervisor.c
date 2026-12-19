#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"

void Supervisor_Run(void)
{
#if SS_SIMULATION
    SsAppStatus recorder;
    SsSample old;
    if (ss_app_status(SS_APP_RECORDER, &recorder) != SS_OK ||
        recorder.phase != SS_APP_STOPPED || recorder.faults != 3u ||
        recorder.generation != 3u || ss_app_port_read_try(SS_PORT_LAST, &old) != SS_EMPTY)
    {
        ss_arch_simulation_end(3u);
    }
    for (uint32_t age = 0u; age < 3u; ++age)
    {
        SsFault f;
        if (ss_kernel_fault_read(age, &f) != SS_OK || f.app != SS_APP_RECORDER ||
            f.generation != 3u - age || f.kind != 6u ||
            (f.status & (1u << 16)) == 0u || f.pc == 0u)
        {
            ss_arch_simulation_end(4u + age);
        }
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
