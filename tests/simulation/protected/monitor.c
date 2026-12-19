#include "ss_kernel.h"
#include "ss_app.h"
#include "ss_protection.h"
#include "ss_config.h"

_Noreturn void ss_arch_simulation_end(uint32_t result);

void monitor_main(void)
{
    SsAppStatus info;
    SsFault fault;
    SsSample sample;

    if (ss_app_status(SS_APP_DEFECT, &info) != SS_OK ||
        info.phase != SS_APP_STOPPED || info.generation != 3 || info.faults != 3)
    {
        ss_arch_simulation_end(1);
    }
    for (uint32_t i = 0; i < 3; ++i)
    {
        if (ss_kernel_fault_read(i, &fault) != SS_OK || fault.app != SS_APP_DEFECT ||
            fault.generation != 3 - i || fault.address != 0x20000000u || fault.kind != 4)
        {
            ss_arch_simulation_end(2);
        }
    }
    if (ss_app_port_read_try(SS_PORT_ALIVE, &sample) != SS_OK || sample.value != 0xa55a)
    {
        ss_arch_simulation_end(3);
    }
    ss_arch_simulation_end(0);
}
