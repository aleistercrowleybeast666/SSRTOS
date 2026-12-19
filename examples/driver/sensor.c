#include "ss_kernel.h"
#include "ss_config.h"
#include "max6675.h"

#define MAX6675_CONVERSION_TICKS 250u
#define MAX6675_CS 0u

static volatile uint16_t temperature_q2;
static volatile Max6675ReadResult status;

void Sensor_Run(void)
{
    uint16_t sample = 0;
    for (;;)
    {
        ss_kernel_time_sleep(MAX6675_CONVERSION_TICKS);
        status = Max6675_ReadQuarterDegrees(SS_DEVICE_SPI1, MAX6675_CS, &sample);
        if (status == MAX6675_OK)
        {
            temperature_q2 = sample;
        }
    }
}
