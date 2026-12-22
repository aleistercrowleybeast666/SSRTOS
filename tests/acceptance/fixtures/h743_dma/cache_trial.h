#ifndef __CACHE_TRIAL_H
#define __CACHE_TRIAL_H

#include "ss_app.h"
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "ss_protection.h"

enum
{
    Trial_FrameTicks = 80u,
    Trial_Magic = 0x53434431u,
    Trial_Fresh = 1u,
    Trial_Busy = 2u,
    Trial_Success = 4u,
    Trial_Timeout = 8u,
    Trial_Held = 16u,
    Trial_Seed = 0x51a70000u
};

/* Delivered by the supervisor to the sole USART owner. Each generation-4
 * transfer publishes the previous supervisor window in both cache lines.
 * The debugger only observes the kernel staging span, never dirty app RAM. */
typedef struct
{
    uint32_t magic, checks, error, round, tick, success, timeouts, first_commit;
    uint32_t identity, fault_tick, pc, sp, status, address, exception_return, last_commit;
} TrialPacket;

_Static_assert(sizeof(TrialPacket) == 64u, "two complete Cortex-M7 cache lines");

static inline uint32_t Trial_Round(void)
{
    return 1u + ss_kernel_time_now() / Trial_FrameTicks;
}

#endif
