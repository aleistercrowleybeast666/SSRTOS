#include "ss_kernel.h"
#include "ss_app.h"
#include "ss_protection.h"
#include "ss_config.h"

_Noreturn void ss_arch_simulation_end(uint32_t result);
static volatile uint32_t counter = 0x10203040u;

void monitor_main(void)
{
    uint32_t control, seen = 0;
    SsAppStatus s;
    SsFault f;
    __asm__ volatile("mrs %0, CONTROL" : "=r"(control));
    if ((control & 1) == 0 || counter != 0x10203040u)
    {
        ss_arch_simulation_end(1);
    }
    if (ss_driver_device_check(0, SS_DRIVER_READ, 2, 2) != SS_OK ||
        ss_driver_device_check(0, SS_DRIVER_WRITE, 2, 2) != SS_DENIED ||
        ss_driver_device_check(0, SS_DRIVER_READ, 3, 3) != SS_DENIED ||
        ss_driver_device_check(0, SS_DRIVER_DMA, 2, 2) != SS_DENIED)
    {
        ss_arch_simulation_end(2);
    }
    ++counter;
    if (ss_kernel_time_sleep(100) != SS_OK)
    {
        ss_arch_simulation_end(3);
    }
    for (uint32_t i = 0; i < 4; ++i)
    {
        if (ss_kernel_fault_read(i, &f) != SS_OK || f.kind != 4 ||
            f.app < 1 || f.app > 4 || f.pc == 0 || (f.status & 2) == 0)
        {
            ss_arch_simulation_end(4 + i);
        }
        if (ss_app_status((SsId)f.app, &s) != SS_OK || s.phase != SS_APP_STOPPED || s.faults != 1)
        {
            ss_arch_simulation_end(10 + i);
        }
        seen |= 1u << f.app;
    }
    if (seen != 0x1eu || counter != 0x10203041u)
    {
        ss_arch_simulation_end(20);
    }
    ss_arch_simulation_end(0);
}
