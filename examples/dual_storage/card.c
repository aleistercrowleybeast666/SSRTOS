#include "ss_services.h"
#include "ss_kernel.h"

void Card_Run(void)
{
    const SsStorageFile files[] = {
        {.ram = ss_service_store_buffer(), .size = SS_STORAGE_BUFFER_BYTES}
    };
    SsStorageVolume volume = {.files = files, .count = 1u};
    for (;;)
    {
        (void)ss_service_store_advance_try(ss_service_storage_memory_step, &volume);
        (void)ss_kernel_job_complete();
    }
}
