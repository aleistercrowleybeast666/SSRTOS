#include "probe.h"
#include "ss_app.h"
#include "ss_config.h"

void Worker_Probe(void)
{
    if (ss_kernel_thread_id() != 3u || ss_arch_cpu_id() != 1u)
    {
        Probe_Fail(0x21u);
    }
    Probe_RunChecks(1u);
}

void Worker_Run(void)
{
    if (ss_kernel_thread_id() != 2u || ss_arch_cpu_id() != 1u)
    {
        Probe_Fail(0x22u);
    }
    for (uint32_t word = 1u; word <= 256u; ++word)
    {
        SsSample request;
        SsDelivery delivery;
        if (ss_app_port_wait(SS_PORT_INPUT, 200u) != SS_OK ||
            ss_app_port_read_try(SS_PORT_INPUT, &request) != SS_OK)
        {
            Probe_Fail(0x23u);
        }
        if (request.value != word || request.sequence != word || request.generation != 1u)
        {
            Probe_Fail(0x24u);
        }
        if (word == 256u && (ss_arch_ipi_count() == 0u || ss_kernel_time_now() < 3u ||
                            atomic_load_explicit(&checkCount, memory_order_relaxed) <= 16u))
        {
            Probe_Fail(0x25u);
        }
        uint32_t result = ((word << 11u) | (word >> 21u)) ^ 0xA5B60001u;
        if (ss_app_port_write(SS_PORT_RESULT, result, &delivery) != SS_OK ||
            delivery.delivered != 2u || delivery.failed != 0u)
        {
            Probe_Fail(0x26u);
        }
    }
    for (;;)
    {
        (void)ss_kernel_time_sleep(1000u);
    }
}
