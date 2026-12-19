#ifndef __SS_KERNEL_H
#define __SS_KERNEL_H

#include "ss_core.h"

#ifdef __cplusplus
extern "C" {
#endif

SsTick ss_kernel_time_now(void);
SsResult ss_kernel_time_sleep(SsTick ticks);
SsResult ss_kernel_thread_yield(void);
SsId ss_kernel_thread_id(void);
void ss_kernel_thread_exit(void);

#ifdef __cplusplus
}
#endif
#endif
