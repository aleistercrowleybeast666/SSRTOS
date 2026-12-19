#include "status.h"

void Worker_Accumulate(void)
{
    SsSample query;
    SsSample sample;
    if (ss_app_port_wait(SS_PORT_QUERY, 30u) != SS_OK ||
        ss_app_port_read_try(SS_PORT_QUERY, &query) != SS_OK || query.value != 2u ||
        ss_app_port_read_try(SS_PORT_LATEST, &sample) != SS_OK || sample.value != 30u)
    {
        Sample_Finish(10u);
    }
    uint32_t sum = 0u;
    for (uint32_t i = 0u; i < query.value; ++i)
    {
        if (ss_app_port_read_try(SS_PORT_STREAM, &sample) != SS_OK ||
            sample.sequence != i + 1u || sample.generation != 1u)
        {
            Sample_Finish(11u);
        }
        sum += sample.value;
    }
    /* An expired snapshot must be invalidated. A stale or duplicate
     * reply cannot complete a later transaction. */
    if (ss_kernel_time_sleep(21u) != SS_OK ||
        ss_app_port_read_try(SS_PORT_LATEST, &sample) != SS_EXPIRED ||
        ss_app_port_read_try(SS_PORT_LATEST, &sample) != SS_EMPTY ||
        ss_app_port_reply(SS_PORT_QUERY, query.sequence + 1u, sum) != SS_STALE ||
        ss_app_port_reply(SS_PORT_QUERY, query.sequence, sum) != SS_OK ||
        ss_app_port_reply(SS_PORT_QUERY, query.sequence, sum) != SS_STALE)
    {
        Sample_Finish(12u);
    }
}
