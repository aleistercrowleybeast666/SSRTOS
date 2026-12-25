/* Read-only test owner. Holds a partially consumed read across job boundaries.
 * The application never reads controller registers. A separate bench observer
 * checks the last command; the application does not infer it from the clock. */
#include "ss_services.h"
#include "ss_media.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_app.h"

typedef enum
{
    CARD_OK, CARD_RIGHT, CARD_START, CARD_POLL, CARD_SLOW, CARD_PUBLISH,
    CARD_CANCEL, CARD_TIMEOUT, CARD_STALE, CARD_BUFFER, CARD_PRIOR, CARD_JOB
} CardTrialResult;

typedef struct
{
    uint32_t phase, inverse, tick, commit;
} CardMarker;

static volatile CardMarker s_read_marker;

static CardTrialResult Card_Publish(uint32_t phase, uint32_t digest)
{
    SsDelivery sent;
    if (ss_app_port_write(SS_PORT_DIGEST, digest, &sent) != SS_OK ||
        ss_app_port_write(SS_PORT_TRIAL, phase, &sent) != SS_OK) { return CARD_PUBLISH; }
    s_read_marker.commit = 0u;
    s_read_marker.phase = phase;
    s_read_marker.inverse = ~phase;
    s_read_marker.tick = ss_kernel_time_now();
    __asm__ volatile("dmb" ::: "memory");
    s_read_marker.commit = UINT32_C(0x57450000) | phase;
    return CARD_OK;
}

static CardTrialResult Card_WaitJobs(uint32_t jobs)
{
    for (uint32_t i = 0u; i < jobs; ++i)
    {
        if (ss_kernel_job_complete() != SS_OK) { return CARD_JOB; }
    }
    return CARD_OK;
}

static CardTrialResult Card_Read(uint32_t phase, uint8_t *block)
{
    const SsTick begin = ss_kernel_time_now();
    if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, 0u, NULL) != SS_WOULD_BLOCK)
    {
        return CARD_START;
    }
    for (uint32_t step = 0u; step < 16384u && ss_kernel_time_now() - begin < 380u; ++step)
    {
        const SsResult result = ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL, 0u, block);
        if (result == SS_OK)
        {
            uint32_t digest = UINT32_C(2166136261);
            for (uint32_t n = 0u; n < 512u; ++n) { digest = (digest ^ block[n]) * 16777619u; }
            return Card_Publish(phase, digest);
        }
        if (result != SS_WOULD_BLOCK) { return CARD_POLL; }
    }
    return CARD_SLOW;
}

static CardTrialResult Card_Arm(uint32_t phase, uint8_t *block)
{
    for (uint32_t n = 0u; n < 512u; ++n) { block[n] = 0xa5u; }
    if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, 0u, NULL) != SS_WOULD_BLOCK)
    {
        return CARD_START;
    }
    /* Open a fresh observation window after submission and before CMD17.
     * At most 15 polls of 32 bytes cannot deliver a complete 512-byte block.
     * A real command observation is required independently. */
    const CardTrialResult marker = Card_Publish(phase, 0u);
    if (marker != CARD_OK) { return marker; }
    for (uint32_t step = 0u; step < 15u; ++step)
    {
        const SsTick begin = ss_kernel_time_now();
        uint32_t reads = 0u;
        while (ss_kernel_time_now() - begin < 2u)
        {
            if (++reads == 4096u) { return CARD_SLOW; }
        }
        if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL, 0u, block) !=
            SS_WOULD_BLOCK) { return CARD_POLL; }
    }
    return CARD_OK;
}

static CardTrialResult Card_Withdraw(uint32_t phase, uint8_t *block)
{
    CardTrialResult r = Card_Arm(phase, block);
    if (r != CARD_OK) { return r; }
    r = Card_WaitJobs(phase == 4u ? 5u : 2u);
    if (r != CARD_OK) { return r; }
    /* Never let a subsequent ordinary read inherit a withdrawal marker. */
    s_read_marker.commit = 0u;
    __asm__ volatile("dmb" ::: "memory");
    if (phase == 6u)
    {
        __asm__ volatile("udf #0");
        return CARD_PRIOR;
    }
    if (phase == 2u)
    {
        if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_CANCEL, 0u, NULL) != SS_OK)
        {
            return CARD_CANCEL;
        }
    }
    else if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL, 0u, block) != SS_TIMEOUT)
    {
        return CARD_TIMEOUT;
    }
    if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL, 0u, block) != SS_STALE)
    {
        return CARD_STALE;
    }
    for (uint32_t n = 0u; n < 512u; ++n)
    {
        if (block[n] != 0xa5u) { return CARD_BUFFER; }
    }
    return CARD_OK;
}

static CardTrialResult Card_Exercise(uint8_t *block)
{
    SsFault prior;
    if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, 1u, NULL) != SS_DENIED) { return CARD_RIGHT; }
    if (ss_kernel_fault_read(0u, &prior) == SS_OK)
    {
        if (prior.app != 1u || prior.generation != 1u || prior.kind != 6u) { return CARD_PRIOR; }
        if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL, 0u, block) != SS_STALE)
        {
            return CARD_STALE;
        }
        return Card_Read(7u, block);
    }
    for (uint32_t phase = 1u; phase <= 5u; phase += 2u)
    {
        CardTrialResult r = Card_Read(phase, block);
        if (r != CARD_OK) { return r; }
        r = Card_WaitJobs(phase == 1u ? 6u : 1u);
        if (r != CARD_OK) { return r; }
        r = Card_Withdraw(phase + 1u, block);
        if (r != CARD_OK) { return r; }
    }
    return CARD_PRIOR;
}

void Card_Run(void)
{
    uint8_t block[512];
    const CardTrialResult result = Card_Exercise(block);
    if (result != CARD_OK) { (void)Card_Publish(128u + (uint32_t)result, 0u); }
    for (;;) { (void)ss_kernel_job_complete(); }
}
