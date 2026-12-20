#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

static volatile uint32_t s_data = 41u;
static volatile uint32_t s_bss;

typedef enum
{
    WORKER_IMAGE_OK,
    WORKER_IMAGE_BAD_LAYOUT,
    WORKER_IMAGE_STALE
} WorkerImageResult;

/* Fixture only. The worker has 16 KiB of aligned private RAM and one
 * descending 8 KiB stack. Poison the last word of slack below it and the
 * first accessible word above the 32-byte MPU guard. Neither word is part
 * of .bss or the live call frames. A resume must preserve both stamps,
 * a start/restart must restore zero and stack paint respectively. */
static WorkerImageResult Worker_CheckImage(uint32_t local)
{
    extern unsigned char __ds, __be;
    const uintptr_t start = (uintptr_t)&__ds;
    const uintptr_t edge = start + 8192u;
    const uint32_t signature = UINT32_C(0x56297ade);
    if ((start & 16383u) != 0u || (uintptr_t)&__be > edge - 4u ||
        (uintptr_t)&local < edge + 1024u || (uintptr_t)&local >= start + 16384u)
    {
        return WORKER_IMAGE_BAD_LAYOUT;
    }
    volatile uint32_t *const slack = (volatile uint32_t *)(edge - 4u);
    volatile uint32_t *const painted = (volatile uint32_t *)(edge + 32u);
    if (*slack != (local == 1u ? 0u : signature) ||
        *painted != (local == 1u ? UINT32_C(0xa5a5a5a5) : ~signature))
    {
        return WORKER_IMAGE_STALE;
    }
    *slack = signature;
    *painted = ~signature;
    return WORKER_IMAGE_OK;
}

/* A stale private image, lost continuation, or accepted peer stop prevents
 * the next expected pulse. No peripheral, DMA or self-restart privilege. */
void Worker_Run(void)
{
    for (uint32_t local = 1u; ; ++local)
    {
        SsDelivery delivery;
        if (Worker_CheckImage(local) != WORKER_IMAGE_OK ||
            ++s_bss != local || ++s_data != 41u + local ||
            ss_app_stop(1u) != SS_DENIED ||
            ss_app_port_write(SS_PORT_PULSE, local, &delivery) != SS_OK ||
            delivery.delivered != 1u || delivery.failed != 0u)
        {
            return;
        }
        /* The two suspended windows put local job four in frame six. The
         * already committed queue entry must be invalidated on fault stop. */
        if (local == 4u && ss_kernel_time_now() < 240u)
        {
            __asm__ volatile("udf #0");
        }
        if (ss_kernel_job_complete() != SS_OK) { return; }
    }
}
