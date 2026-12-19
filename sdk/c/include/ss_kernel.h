#ifndef __SS_KERNEL_H
#define __SS_KERNEL_H

#include "ss_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    uint32_t thread_remaining;
    uint32_t app_remaining;
    uint32_t thread_exhaustions;
    uint32_t app_exhaustions;
    uint32_t missed_deadlines;
    uint32_t frame_phase;
    uint32_t thread_used_low;
    uint32_t app_used_low;
} SsBudget;

SsResult ss_kernel_job_complete(void);
SsResult ss_kernel_thread_budget(SsBudget *budget);
SsTick ss_kernel_time_now(void);
SsResult ss_kernel_time_sleep(SsTick ticks);
SsResult ss_kernel_thread_yield(void);
SsId ss_kernel_thread_id(void);
void ss_kernel_thread_exit(void);

#ifdef __cplusplus
}
#endif
#endif
