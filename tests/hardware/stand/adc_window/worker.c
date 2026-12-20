/* Internal reference and a pin-free CH1 comparator only. No ADC DMA or IRQ.
 * The next job must observe expiry before it can start a fresh conversion. */
#include "ss_app.h"
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "stand_plan.h"

#define FAILURE_BIT UINT32_C(0x80000000)
#define POLL_LIMIT 64u

static void Worker_Publish(uint32_t value)
{
    SsDelivery delivery;
    if (ss_app_port_write(SS_PORT_PULSE, value, &delivery) != SS_OK ||
        delivery.delivered != 1u || delivery.failed != 0u)
    {
        for (;;) { (void)ss_kernel_job_complete(); }
    }
}

static _Noreturn void Worker_Fail(uint32_t code)
{
    Worker_Publish(FAILURE_BIT | code);
    for (;;) { (void)ss_kernel_job_complete(); }
}

static uint32_t Timer_ReadField(SsTimerField field)
{
    uint32_t value = UINT32_MAX;
    if (ss_driver_timer_query(STAND_TIMER, field, &value) != SS_OK) { Worker_Fail(1u); }
    return value;
}

static uint32_t Timer_BeginRound(uint32_t round)
{
    uint32_t last = 0u;
    if (round > 1u)
    {
        const uint32_t previous = 1000u + 250u * ((round - 1u) % 4u);
        if (ss_driver_timer_run(STAND_TIMER, 0u) != SS_OK ||
            Timer_ReadField(SS_TIMER_RUNNING) != 0u ||
            Timer_ReadField(SS_TIMER_UPDATED) != 1u ||
            Timer_ReadField(SS_TIMER_COMPARED) != 1u ||
            ss_driver_timer_read(STAND_TIMER, &last) != SS_OK || last >= previous)
        {
            Worker_Fail(2u);
        }
    }
    const uint32_t period = 1000u + 250u * (round % 4u);
    if (ss_driver_timer_reset(STAND_TIMER) != SS_OK ||
        Timer_ReadField(SS_TIMER_PERIOD_US) != 60000u ||
        ss_driver_timer_configure(STAND_TIMER, period) != SS_OK ||
        ss_driver_pwm_write(STAND_TIMER, 1u, period / 4u) != SS_OK ||
        Timer_ReadField(SS_TIMER_PULSE_US) != period / 4u ||
        Timer_ReadField(SS_TIMER_UPDATED) != 0u)
    {
        Worker_Fail(3u);
    }
    if (ss_driver_timer_run(STAND_TIMER, 1u) != SS_OK ||
        ss_driver_timer_configure(STAND_TIMER, 500u) != SS_BUSY)
    {
        Worker_Fail(4u);
    }
    return last;
}

static void Adc_CheckWithoutResult(uint32_t channel, SsResult expected, uint32_t tag)
{
    uint32_t value = UINT32_MAX;
    const SsResult status = ss_driver_adc_read(STAND_ADC, channel, &value);
    if (status != expected || value != UINT32_MAX)
    {
        Worker_Fail((tag << 16) | (((uint32_t)(-status) & 0xffu) << 8) |
                    (value == UINT32_MAX ? 0u : 1u));
    }
}

static uint32_t Adc_ReadSample(uint32_t *polls)
{
    Adc_CheckWithoutResult(STAND_CHANNEL, SS_WOULD_BLOCK, 10u);
    for (uint32_t i = 1u; i <= POLL_LIMIT; ++i)
    {
        uint32_t value = UINT32_MAX;
        const SsResult result = ss_driver_adc_read(STAND_ADC, STAND_CHANNEL, &value);
        if (result == SS_OK)
        {
            *polls = i;
            return value;
        }
        if (result != SS_WOULD_BLOCK || value != UINT32_MAX)
        {
            Worker_Fail((11u << 16) | ((uint32_t)(-result) & 0xffu));
        }
    }
    Worker_Fail(12u);
}

void Worker_Run(void)
{
    uint32_t polls = 0u;
    (void)Adc_ReadSample(&polls); /* Allow the internal path to settle. */
    for (uint32_t round = 1u; ; ++round)
    {
        const uint32_t stopped = Timer_BeginRound(round);
        Adc_CheckWithoutResult(STAND_CHANNEL - 1u, SS_DENIED, 13u);
        if (round > 1u) { Adc_CheckWithoutResult(STAND_CHANNEL, SS_TIMEOUT, 14u); }
        const uint32_t raw = Adc_ReadSample(&polls);
        if (raw < 900u || raw > 3200u) { Worker_Fail((15u << 16) | raw); }

        /* Never collect this one. Check next frame that expiry was not
         * mistaken for a successful result, even after hardware finished. */
        Adc_CheckWithoutResult(STAND_CHANNEL, SS_WOULD_BLOCK, 16u);
        uint32_t peak = 0u;
        uint32_t counts = 0u;
#ifdef SS_CYCLE_BUDGET
        SsMeter meter;
        if (ss_kernel_thread_meter(&meter) != SS_OK || meter.counts_per_tick == 0u ||
            meter.app_budget_irqs != 0u || meter.app_peak_excess != 0u ||
            meter.thread_peak_excess != 0u)
        {
            Worker_Fail(17u);
        }
        peak = meter.app_peak_svc;
        counts = meter.counts_per_tick;
#endif
        Worker_Publish(round);
        Worker_Publish(raw);
        Worker_Publish(polls);
        Worker_Publish(stopped);
        Worker_Publish(peak);
        Worker_Publish(counts);
        if (ss_kernel_job_complete() != SS_OK) { Worker_Fail(18u); }
    }
}
