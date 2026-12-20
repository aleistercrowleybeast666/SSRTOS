#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "records.h"

_Static_assert(SS_RECORD_BYTES_SAMPLE == sizeof(Telemetry) && SS_RECORD_VERSION_SAMPLE == 3u,
               "Publisher wire contract");

void Publisher_Run(void)
{
    for (uint32_t round = 1u; ; ++round)
    {
        Telemetry frame;
        SsDelivery delivery;
        frame.round = round;
        frame.inverse = ~round;
        for (uint32_t i = 0u; i < 28u; ++i)
        {
            frame.channels[i] = Telemetry_MakeChannelValue(round, i);
        }
        if (ss_app_port_write(SS_PORT_SAMPLE, round, &delivery) != SS_DENIED)
        {
            return;
        }
        const SsResult result = ss_app_port_write_bytes(SS_PORT_SAMPLE, &frame, sizeof(frame),
                                                       &delivery);
        /* Reader 2 stops after accepting the fifth frame. Do not republish
         * to successful destinations when a fanout is only partial. */
        if (round <= 5u)
        {
            if (result != SS_OK || delivery.delivered != 7u || delivery.failed != 0u)
            {
                return;
            }
        }
        else if (result != SS_PARTIAL || delivery.delivered != 3u ||
                 delivery.failed != 4u || delivery.first_error != SS_STATE)
        {
            return;
        }
        frame.round = 0u;
        if (ss_kernel_job_complete() != SS_OK) { return; }
    }
}
