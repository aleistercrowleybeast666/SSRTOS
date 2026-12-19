/* Trusted Standard threads. No radio, pin or flash access. */
#include "ss_kernel.h"
#include "ss_comm.h"
#if SS_SIMULATION
_Noreturn void ss_arch_simulation_end(uint32_t status);
#endif

static volatile uint32_t lastCheck;

static _Noreturn void Probe_Finish(uint32_t code)
{
    lastCheck = code;
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    for (;;)
    {
        (void)ss_kernel_time_sleep(1000u);
    }
#endif
}

void Primary_Run(void)
{
    if (ss_kernel_thread_id() != 0u || ss_comm_notify_wait(3u) != SS_TIMEOUT)
    {
        Probe_Finish(1u);
    }
    for (uint32_t pass = 1u; pass <= 256u; ++pass)
    {
        if (ss_comm_notify_send(1u, pass) != SS_OK || ss_comm_notify_wait(20u) != SS_OK ||
            ss_comm_notify_take_try() != (pass ^ 0x55AA0000u))
        {
            Probe_Finish(0x200u + pass);
        }
        uint32_t before = ss_kernel_time_now();
        if (ss_kernel_time_sleep(1u) != SS_OK || ss_kernel_time_now() == before)
        {
            Probe_Finish(0x400u + pass);
        }
    }
    Probe_Finish(ss_kernel_time_now() >= 259u ? 0u : 4u);
}
