#ifndef __JOB_H
#define __JOB_H
#include "ss_kernel.h"
#include "ss_app.h"
#include "ss_config.h"

static inline _Noreturn void Job_ExceedBudget(void)
{
    for (;;) { __asm__ volatile("nop"); }
}

#endif
