#include "counter.h"
#include "ss_driver.h"
#include <stddef.h>

/* Only actual SSRTOS grants authorize the request. Keep output local until success. */
CounterReadResult Counter_TryRead(SsId timer, uint32_t *value)
{
    if (value == NULL)
    {
        return COUNTER_READ_FAILED;
    }
    uint32_t sample;
    const SsResult result = ss_driver_timer_read(timer, &sample);
    if (result == SS_DENIED)
    {
        return COUNTER_READ_DENIED;
    }
    if (result != SS_OK)
    {
        return COUNTER_READ_FAILED;
    }
    *value = sample;
    return COUNTER_READ_OK;
}
