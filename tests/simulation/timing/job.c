#include "ss_app.h"
#include "ss_config.h"
static uint32_t count;
void job_main(void)
{
    SsDelivery report;
    ss_app_port_write(SS_PORT_COUNT, ++count, &report);
    for (;;)
    {
        __asm__ volatile("nop");
    }
}
