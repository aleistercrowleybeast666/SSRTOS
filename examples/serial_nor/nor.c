#include "ss_services.h"
#include "ss_kernel.h"

void Nor_Run(void)
{
    const SsMediaExtent files[] = {{.first = 0u, .count = 1u}};
    SsMediaVolume volume = {.files = files, .count = 1u};
    for (;;)
    {
        /* Each call advances at most one bounded stage in the owner's budget. */
        const SsTick start = ss_kernel_time_now();
        for (uint32_t n = 0u; n < 128u && ss_kernel_time_now() - start < 12u; ++n)
        {
            const SsStorageResult r = ss_service_store_advance_try(ss_service_media_step, &volume);
            if (r != SS_STORAGE_WAIT) { break; }
        }
        (void)ss_kernel_job_complete();
    }
}
