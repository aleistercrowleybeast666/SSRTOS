#include "max6675.h"
#include "ss_kernel.h"

/* The package requires a 1 kHz tick and an initially inactive CS. */
enum { ConversionTicks = 250 };

SsResult Max6675_WaitConversion(void)
{
    return ss_kernel_time_sleep(ConversionTicks);
}
