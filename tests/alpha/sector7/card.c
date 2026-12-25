/* Test-only erase interruption. No arbitrary operation or address. */
#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_protection.h"

static volatile uint32_t s_sector_permit;
static volatile uint32_t s_blocked[4];

static uint8_t Card_Matches(uint32_t offset)
{
    uint8_t block[32];
    const uint32_t address = UINT32_C(0x7000) + offset;
    const SsTick start = ss_kernel_time_now();
    if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, address, NULL) != SS_WOULD_BLOCK)
    {
        return 0u;
    }
    for (uint32_t n = 0u; n < 64u && ss_kernel_time_now() - start < 6u; ++n)
    {
        const SsResult r = ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL,
                                               address, block);
        if (r == SS_WOULD_BLOCK) { continue; }
        if (r != SS_OK) { return 0u; }
        for (uint32_t i = 0u; i < 32u; ++i)
        {
            const uint8_t want = offset == 0u && i < 16u ? Sector_Marker(i) : 0xffu;
            if (block[i] != want) { return 0u; }
        }
        return 1u;
    }
    return 0u;
}

static void Card_InterruptErase(void)
{
    s_sector_permit = 0u;
    /* Verify independently of both the client and the earlier Standard reader. */
    for (uint32_t offset = 0u; offset < 4096u; offset += 32u)
    {
        if (!Card_Matches(offset)) { s_blocked[3] = 1u; return; }
        (void)ss_kernel_job_complete();
    }
    if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_ERASE, 0x7000u, NULL) != SS_WOULD_BLOCK)
    {
        s_blocked[3] = 2u;
        return;
    }
    /* One poll per job. 5 issue/wait/drain triplets then the 0x20 command.
     * No completion poll and no repeat. Hardware CCR/AR must independently
     * confirm submission, even if every call here returned WOULD_BLOCK. */
    for (uint32_t n = 0u; n < 16u; ++n)
    {
        if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_ERASE | SS_MEDIA_POLL,
                                0x7000u, NULL) != SS_WOULD_BLOCK)
        {
            s_blocked[3] = 3u;
            return;
        }
        (void)ss_kernel_job_complete();
    }
    __asm__ volatile("udf #0");
    s_blocked[3] = 4u;
}

static void Card_CheckIsolated(void)
{
    const SsResult prior = ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_ERASE | SS_MEDIA_POLL,
                                                0x7000u, NULL);
    const SsResult fresh = ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, 0x7000u, NULL);
    s_blocked[0] = (uint32_t)prior;
    s_blocked[1] = (uint32_t)fresh;
    if (prior == SS_FAULT && fresh == SS_FAULT) { ++s_blocked[2]; }
    else { s_blocked[3] = 5u; }
}

void Card_Run(void)
{
    const SsMediaExtent files[] = {{.first = 7u, .count = 1u}};
    SsMediaVolume volume = {.files = files, .count = 1u};
    SsFault prior;
    const uint8_t restarted = (uint8_t)(ss_kernel_fault_read(0u, &prior) == SS_OK);
    for (;;)
    {
        if (s_blocked[3] == 0u)
        {
            if (restarted) { Card_CheckIsolated(); }
            else if (s_sector_permit == SECTOR_PERMIT) { Card_InterruptErase(); }
            else
            {
                const SsTick start = ss_kernel_time_now();
                for (uint32_t n = 0u; n < 64u && ss_kernel_time_now() - start < 6u; ++n)
                {
                    (void)ss_service_store_advance_try(ss_service_media_step, &volume);
                }
            }
        }
        (void)ss_kernel_job_complete();
    }
}
