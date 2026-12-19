/* bxCAN silent loopback. PB8 RX only for bus synchronization. No TX pad. */
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

typedef struct
{
    uint32_t magic;
    uint32_t version;
    uint32_t failure;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t frames;
    uint32_t checks;
    uint32_t commit;
} CanReport;

static volatile CanReport s_bench_report;

static _Noreturn void Can_Fail(uint32_t reason)
{
    s_bench_report.failure = reason;
    for (;;) { (void)ss_kernel_time_sleep(50u); }
}

void Can_Run(void)
{
    const SsId channel = SS_DEVICE_CAN1;
    s_bench_report.magic = UINT32_C(0x53534243);
    s_bench_report.version = 1u;
    uint32_t word = 0u;
    if (ss_driver_can_send(channel, 0x124u, 1u) != SS_DENIED ||
        ss_driver_can_receive_try(channel, 0x124u, &word) != SS_DENIED)
    {
        Can_Fail(1u);
    }
    for (uint32_t n = 1u; ; ++n)
    {
        const uint32_t data = UINT32_C(0x9e3779b9) * n;
        uint32_t start;
        uint32_t stop;
        if (ss_driver_timer_read(SS_DEVICE_TIM2, &start) != SS_OK ||
            ss_driver_can_send(channel, 0x123u, data) != SS_OK ||
            ss_kernel_time_sleep(2u) != SS_OK)
        {
            Can_Fail(2u);
        }
        if (ss_driver_can_receive_try(channel, 0x123u, &word) != SS_OK || word != data)
        {
            Can_Fail(3u);
        }
        if (ss_driver_can_receive_try(channel, 0x123u, &word) != SS_WOULD_BLOCK ||
            ss_driver_timer_read(SS_DEVICE_TIM2, &stop) != SS_OK || start == stop)
        {
            Can_Fail(4u);
        }
        s_bench_report.rounds = n;
        s_bench_report.ticks = ss_kernel_time_now();
        s_bench_report.frames = n;
        s_bench_report.checks = 15u;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = n;
    }
}
