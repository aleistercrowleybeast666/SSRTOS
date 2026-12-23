/* This is a dedicated SoftRt job, never a hard path or an interrupt. */
#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_fat_card.h"

void Card_Run(void)
{
    SsStorageResult status = ss_service_fat_card_mount();
    for (;;)
    {
        if (status == SS_STORAGE_OK)
        {
            const SsStorageResult r = ss_service_store_advance_try(ss_service_fat_card_step, NULL);
            if (r == SS_STORAGE_QUARANTINED) { status = r; }
        }
        /* An unmounted or quarantined volume stays offline. Other applications
         * and the separate RAM journal have their own windows and state. */
        if (ss_kernel_job_complete() != SS_OK) { return; }
    }
}
