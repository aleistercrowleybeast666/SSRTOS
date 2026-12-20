/* Internal ADC reference on STM32F103C8. No external pins are routed. */
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

enum { ReferenceChannel = 17u, SamplesPerWindow = 16u };

typedef struct
{
    uint32_t windows;
    uint32_t mean;
    uint32_t minimum;
    uint32_t maximum;
    uint32_t errors;
} ReferenceReport;

static volatile ReferenceReport s_report;

static _Noreturn void Reference_Stop(void)
{
    ++s_report.errors;
    for (;;)
    {
        (void)ss_kernel_time_sleep(500u);
    }
}

void Reference_Run(void)
{
    uint32_t raw = UINT32_MAX;
    if (ss_driver_adc_read(SS_DEVICE_ADC1, ReferenceChannel - 1u, &raw) != SS_DENIED ||
        raw != UINT32_MAX)
    {
        Reference_Stop();
    }

    /* Discard the first conversion after powering up the internal path. */
    if (ss_driver_adc_read(SS_DEVICE_ADC1, ReferenceChannel, &raw) != SS_OK)
    {
        Reference_Stop();
    }

    for (;;)
    {
        uint32_t minimum = 4095u;
        uint32_t maximum = 0u;
        uint32_t sum = 0u;
        for (uint32_t i = 0u; i < SamplesPerWindow; ++i)
        {
            if (ss_driver_adc_read(SS_DEVICE_ADC1, ReferenceChannel, &raw) != SS_OK || raw > 4095u)
            {
                Reference_Stop();
            }
            minimum = raw < minimum ? raw : minimum;
            maximum = raw > maximum ? raw : maximum;
            sum += raw;
            if (ss_kernel_time_sleep(5u) != SS_OK)
            {
                Reference_Stop();
            }
        }
        s_report.mean = (sum + SamplesPerWindow / 2u) / SamplesPerWindow;
        s_report.minimum = minimum;
        s_report.maximum = maximum;
        ++s_report.windows;
    }
}
