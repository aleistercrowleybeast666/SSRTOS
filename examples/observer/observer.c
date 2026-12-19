#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_service.h"
#include "ss_test.h"

void Observer_Run(void)
{
    for (;;)
    {
        if (ss_service_debug_publish() != SS_OK)
        {
#if SS_SIMULATION
            ss_arch_simulation_end(1u);
#else
            ss_kernel_thread_exit();
            return;
#endif
        }
#if SS_SIMULATION
        if (ss_kernel_time_now() >= 100u)
        {
            SsFault record;
            if (ss_kernel_fault_read(0u, &record) != SS_DENIED ||
                ss_kernel_fault_read(1u, &record) != SS_OK ||
                record.kind != 0x80u || record.app != 1u || record.thread != 1u)
            {
                ss_arch_simulation_end(2u);
            }
            ss_arch_simulation_end(0u);
        }
#endif
        (void)ss_kernel_time_sleep(100u);
    }
}
