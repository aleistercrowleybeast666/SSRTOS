#include "ss_services.h"
#include "ss_kernel.h"

void Audit_Run(void)
{
    uint8_t *memory = ss_service_store_buffer();
    const SsStorageFile files[] = {
        {.ram = memory, .size = 1024u}, {.ram = memory + 1024u, .size = 512u}
    };
    SsStorageVolume volume = {.files = files, .count = 2u};
    for (;;)
    {
        /* Two slots for a log and a fault. Each takes two 32-byte steps on RAM. */
        for (uint32_t n = 0u; n < 4u; ++n)
        {
            (void)ss_service_store_advance_try(ss_service_storage_memory_step, &volume);
        }
        SsStoreStats log, fault;
        SsDelivery sent;
        if (ss_service_store_stats(0u, &log) == SS_STORAGE_OK &&
            ss_service_store_stats(1u, &fault) == SS_STORAGE_OK)
        {
            (void)ss_app_port_write(SS_PORT_COUNT, (fault.written << 24u) |
                (log.written & UINT32_C(0x00ffffff)), &sent);
        }
        (void)ss_kernel_job_complete();
    }
}
