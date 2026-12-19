/* Internal compare only. The fixture assigns no timer output or GPIO pin. */
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_driver.h"
#include "ss_app.h"
#include "stand_plan.h"

typedef struct
{
    uint32_t magic;
    uint32_t version;
    uint32_t failure;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t peer;
    uint32_t checks;
    uint32_t commit;
    uint32_t period;
    uint32_t pulse;
    uint32_t stopped;
    uint32_t compared;
    uint32_t updated;
    uint32_t generation;
} TimerReport;

_Static_assert(sizeof(TimerReport) == 14u * 4u, "timer report layout");
static volatile TimerReport s_bench_report;

static _Noreturn void Timer_Fail(uint32_t reason)
{
    s_bench_report.failure = reason;
    (void)ss_driver_timer_run(STAND_TIMER, 0u);
    for (;;)
    {
        (void)ss_kernel_time_sleep(100u);
    }
}

static uint32_t Timer_ReadField(SsTimerField field)
{
    uint32_t value;
    if (ss_driver_timer_query(STAND_TIMER, field, &value) != SS_OK)
    {
        Timer_Fail(1u);
    }
    return value;
}

void Timer_Run(void)
{
    uint32_t value = UINT32_C(0x55555555);
    s_bench_report.magic = UINT32_C(0x53535431);
    s_bench_report.version = 1u;
    if (ss_driver_timer_run(STAND_TIMER, 2u) != SS_INVALID ||
        ss_driver_timer_query(STAND_TIMER, (SsTimerField)5, &value) != SS_INVALID ||
        value != UINT32_C(0x55555555) ||
        ss_driver_pwm_write(STAND_TIMER, 2u, 1u) != SS_DENIED ||
        ss_driver_timer_configure(STAND_TIMER, 1u) != SS_INVALID ||
        ss_driver_timer_configure(STAND_TIMER, 60001u) != SS_INVALID)
    {
        Timer_Fail(2u);
    }

    uint32_t last = 0u;
    for (uint32_t n = 1u; ; ++n)
    {
        if (ss_driver_timer_reset(STAND_TIMER) != SS_OK ||
            Timer_ReadField(SS_TIMER_RUNNING) != 0u ||
            Timer_ReadField(SS_TIMER_PERIOD_US) != 60000u ||
            Timer_ReadField(SS_TIMER_PULSE_US) != 0u)
        {
            Timer_Fail(3u);
        }
        const uint32_t period = 1000u + 250u * (n % 4u);
        const uint32_t pulse = period * (1u + n % 7u) / 8u;
        if (ss_driver_timer_configure(STAND_TIMER, period) != SS_OK ||
            ss_driver_pwm_write(STAND_TIMER, 1u, period + 1u) != SS_INVALID ||
            ss_driver_pwm_write(STAND_TIMER, 1u, pulse) != SS_OK ||
            Timer_ReadField(SS_TIMER_PERIOD_US) != period ||
            Timer_ReadField(SS_TIMER_PULSE_US) != pulse ||
            Timer_ReadField(SS_TIMER_COMPARED) != 0u ||
            Timer_ReadField(SS_TIMER_UPDATED) != 0u)
        {
            Timer_Fail(4u);
        }
        if (ss_driver_timer_run(STAND_TIMER, 1u) != SS_OK ||
            Timer_ReadField(SS_TIMER_RUNNING) != 1u ||
            ss_driver_timer_configure(STAND_TIMER, 500u) != SS_BUSY ||
            ss_driver_pwm_write(STAND_TIMER, 1u, 0u) != SS_BUSY ||
            ss_kernel_time_sleep(8u) != SS_OK ||
            ss_driver_timer_run(STAND_TIMER, 0u) != SS_OK ||
            Timer_ReadField(SS_TIMER_RUNNING) != 0u)
        {
            Timer_Fail(5u);
        }

        const uint32_t compared = Timer_ReadField(SS_TIMER_COMPARED);
        const uint32_t updated = Timer_ReadField(SS_TIMER_UPDATED);
        uint32_t stopped;
        if (compared != 1u || updated != 1u ||
            ss_driver_timer_read(STAND_TIMER, &stopped) != SS_OK || stopped >= period ||
            ss_kernel_time_sleep(2u) != SS_OK ||
            ss_driver_timer_read(STAND_TIMER, &value) != SS_OK || value != stopped)
        {
            Timer_Fail(6u);
        }
        SsSample sample;
        if (ss_app_port_read_try(SS_PORT_PROOF, &sample) != SS_OK ||
            sample.value != UINT32_C(0x53535443) || sample.generation != 1u ||
            sample.sequence == last)
        {
            Timer_Fail(7u);
        }
        last = sample.sequence;
        s_bench_report.generation = 0u;
        s_bench_report.rounds = n;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.period = period;
        s_bench_report.pulse = pulse;
        s_bench_report.stopped = stopped;
        s_bench_report.compared = compared;
        s_bench_report.updated = updated;
        s_bench_report.peer = last;
        s_bench_report.ticks = ss_kernel_time_now();
        s_bench_report.checks = 127u;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = n;
        s_bench_report.generation = n;
    }
}
