/* Read-only fault fixture. The controller and its sector are statically constrained. */
#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_protection.h"

typedef struct
{
    uint32_t issued, tick, stage, fault_tick, stale, checks, blocked, bad;
} CardWitness;

static volatile CardWitness s_card_witness;

static void Card_TryInterruptRead(uint8_t *block)
{
    if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, 0x6000u, NULL) != SS_DENIED ||
        ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, 0x7000u, NULL) != SS_WOULD_BLOCK)
    {
        s_card_witness.bad = 1u;
        return;
    }
    /* Each call in this fixture occupies a different job. Status, ID and
     * finally a 32-byte indirect read. The debugger checks the actual FIFO. */
    for (uint32_t i = 1u; i <= 7u; ++i)
    {
        if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL, 0x7000u, block)
            != SS_WOULD_BLOCK)
        {
            s_card_witness.bad = 2u;
            return;
        }
        s_card_witness.issued = i;
        s_card_witness.tick = ss_kernel_time_now();
        (void)ss_kernel_job_complete();
    }
    s_card_witness.stage = 1u;
    for (uint32_t n = 0u; n < 6u; ++n) { (void)ss_kernel_job_complete(); }
    __asm__ volatile("udf #0");
    s_card_witness.bad = 3u;
}

static void Card_ProbeRecovery(uint8_t *block)
{
    for (uint32_t i = 0u; i < 32u; ++i) { block[i] = 0x56u; }
    const SsResult result = ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL,
                                                 0x7000u, block);
    s_card_witness.stale = (uint32_t)result;
    for (uint32_t i = 0u; i < 32u; ++i)
    {
        if (block[i] != 0x56u) { s_card_witness.bad = 4u; return; }
    }
    if (result == SS_STALE) { s_card_witness.stage = 2u; }
    else if (result == SS_FAULT) { s_card_witness.stage = 3u; }
    else { s_card_witness.bad = 5u; }
}

void Card_Run(void)
{
    const SsMediaExtent files[] = {{.first = 7u, .count = 1u}};
    SsMediaVolume volume = {.files = files, .count = 1u};
    uint8_t block[32];
    SsFault prior;
    if (ss_kernel_fault_read(0u, &prior) != SS_OK) { Card_TryInterruptRead(block); }
    else
    {
        s_card_witness.fault_tick = prior.tick;
        Card_ProbeRecovery(block);
    }
    for (;;)
    {
        if (s_card_witness.bad == 0u)
        {
            if (s_card_witness.stage == 3u)
            {
                if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, 0x7000u, NULL) == SS_FAULT)
                {
                    ++s_card_witness.blocked;
                }
                else { s_card_witness.bad = 6u; }
            }
            else if (s_card_witness.stage == 2u)
            {
                const SsTick start = ss_kernel_time_now();
                for (uint32_t n = 0u; n < 64u && ss_kernel_time_now() - start < 6u; ++n)
                {
                    (void)ss_service_store_advance_try(ss_service_media_step, &volume);
                }
            }
            ++s_card_witness.checks;
        }
        (void)ss_kernel_job_complete();
    }
}
