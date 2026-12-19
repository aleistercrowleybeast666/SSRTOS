#include "status.h"

void Archive_Defer(void)
{
    SsSample first;
    if (ss_kernel_time_sleep(5u) != SS_OK ||
        ss_app_port_read_try(SS_PORT_SLOW, &first) != SS_OK || first.value != 12u ||
        ss_app_port_read_try(SS_PORT_SLOW, &first) != SS_EMPTY)
    {
        Sample_Finish(20u);
    }
}
