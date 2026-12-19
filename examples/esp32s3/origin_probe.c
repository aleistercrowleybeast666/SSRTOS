#include "probe.h"
#include "ss_comm.h"

uint32_t Origin_GetChecks(void)
{
    return atomic_load_explicit(&checkCount, memory_order_relaxed);
}

void Origin_Probe(void)
{
    if (ss_arch_cpu_id() != 0u || ss_kernel_thread_id() != 1u ||
        ss_comm_notify_send(0u, 32u) != SS_OK)
    {
        Probe_Fail(0x10u);
    }
    Probe_RunChecks(0u);
}
