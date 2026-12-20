#include "ss_config.h"
#include "ss_kernel.h"

#define SENSOR_SAMPLE_TICKS 500u
#define SENSOR_POLL_TICKS 1u

/* The only I2C1 user in this demo is the optional TMP102 package. */
#ifdef SS_DEVICE_I2C1
#include "ss_drivers.h"
#include "drivers/tmp102/tmp102.h"

static volatile int16_t s_temperature_q4;
static volatile uint32_t s_samples;
static volatile Tmp102ReadResult s_read;
static volatile SsResult s_transport;
static volatile SsResult s_cleanup;
static volatile SsResult s_wait;

static void Sensor_Sample(void)
{
    Tmp102Reader reader = {.bus = SS_DEVICE_I2C1};
    int16_t sample = 0;
    s_wait = ss_driver_package_init();
    while (s_wait == SS_OK)
    {
        const Tmp102ReadResult status = Tmp102_TryRead(&reader, &sample);
        s_transport = reader.transport;
        s_read = status;
        if (status == TMP102_READY)
        {
            s_temperature_q4 = sample;
            ++s_samples;
        }
        else if (status != TMP102_PENDING)
        {
            break;
        }
        s_wait = ss_kernel_time_sleep(status == TMP102_PENDING ? SENSOR_POLL_TICKS : SENSOR_SAMPLE_TICKS);
    }
    if (reader.generation != 0u)
    {
        s_cleanup = Tmp102_Cancel(&reader);
    }
}
#endif

void Sensor_Run(void)
{
#ifdef SS_DEVICE_I2C1
    Sensor_Sample();
#endif
    /* Unregistered projects stay idle. Failures keep the last diagnostics. */
    while (ss_kernel_time_sleep(SENSOR_SAMPLE_TICKS) == SS_OK)
    {
    }
}
