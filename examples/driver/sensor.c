#include "ss_drivers.h"
#include "ss_config.h"
#include "max6675.h"

#define MAX6675_CS 0u

static volatile uint16_t s_temperature_q2;
static volatile Max6675ReadResult s_status;

void Sensor_Run(void)
{
    uint16_t sample = 0;
    SsResult wait = ss_driver_package_init();
    for (;;)
    {
        if (wait == SS_OK)
        {
            s_status = Max6675_ReadQuarterDegrees(SS_DEVICE_SPI1, MAX6675_CS, &sample);
            if (s_status == MAX6675_OK)
            {
                s_temperature_q2 = sample;
            }
        }
        else
        {
            s_status = MAX6675_IO_ERROR;
        }
        wait = Max6675_WaitConversion();
    }
}
