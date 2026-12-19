/* Internal reference only. The timer is a counter with no enabled output. */
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "stand_plan.h"

enum { SampleCount = 32, TimerModulus = 60000 };

typedef struct
{
    uint32_t magic;
    uint32_t version;
    uint32_t failure;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t conversions;
    uint32_t checks;
    uint32_t commit;
    uint32_t channel;
    uint32_t elapsed;
    uint32_t samples[SampleCount];
    uint32_t generation;
} ReferenceReport;

_Static_assert(sizeof(ReferenceReport) == 43u * 4u, "ADC report layout");
static volatile ReferenceReport s_bench_report;

static _Noreturn void Reference_Fail(uint32_t reason)
{
    s_bench_report.failure = reason;
    for (;;)
    {
        (void)ss_kernel_time_sleep(100u);
    }
}

static uint32_t Reference_ReadCounter(void)
{
    uint32_t stamp = 0u;
    if (ss_driver_timer_read(STAND_TIMER, &stamp) != SS_OK || stamp >= TimerModulus)
    {
        Reference_Fail(2u);
    }
    return stamp;
}

void Reference_Run(void)
{
    s_bench_report.magic = UINT32_C(0x53534131);
    s_bench_report.version = 1u;
    s_bench_report.channel = STAND_CHANNEL;
    uint32_t value = UINT32_C(0x55555555);
    if (ss_driver_adc_read(STAND_ADC, STAND_CHANNEL - 1u, &value) != SS_DENIED ||
        value != UINT32_C(0x55555555))
    {
        Reference_Fail(1u);
    }
    /* Throw away the first result after internal-path startup. */
    if (ss_driver_adc_read(STAND_ADC, STAND_CHANNEL, &value) != SS_OK)
    {
        Reference_Fail(3u);
    }
    uint32_t samples[SampleCount];
    for (uint32_t n = 1u; ; ++n)
    {
        const uint32_t start = Reference_ReadCounter();
        const SsTick before = ss_kernel_time_now();
        for (unsigned i = 0u; i < SampleCount; ++i)
        {
            if (ss_driver_adc_read(STAND_ADC, STAND_CHANNEL, &samples[i]) != SS_OK)
            {
                Reference_Fail(4u);
            }
            if (samples[i] < 900u || samples[i] > 3200u)
            {
                Reference_Fail(5u);
            }
        }
        const uint32_t end = Reference_ReadCounter();
        const SsTick now = ss_kernel_time_now();
        const uint32_t dt = (end + TimerModulus - start) % TimerModulus;
        if (dt == 0u || now - before >= 60u)
        {
            Reference_Fail(6u);
        }

        s_bench_report.generation = 0u;
        s_bench_report.rounds = n;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.elapsed = dt;
        s_bench_report.ticks = now;
        s_bench_report.conversions = n * SampleCount;
        for (unsigned i = 0u; i < SampleCount; ++i)
        {
            s_bench_report.samples[i] = samples[i];
        }
        s_bench_report.checks = 31u;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = n;
        s_bench_report.generation = n;
        if (ss_kernel_time_sleep(20u) != SS_OK)
        {
            Reference_Fail(7u);
        }
    }
}
