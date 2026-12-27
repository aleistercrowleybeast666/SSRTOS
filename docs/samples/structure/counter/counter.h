#ifndef __COUNTER_H
#define __COUNTER_H

#include "ss_core.h"

typedef enum
{
    COUNTER_READ_OK,
    COUNTER_READ_DENIED,
    COUNTER_READ_FAILED
} CounterReadResult;

CounterReadResult Counter_TryRead(SsId timer, uint32_t *value);

#endif
