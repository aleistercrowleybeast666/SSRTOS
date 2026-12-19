/* No pad selected. Exercise both FD and classical frames in internal loopback. */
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

static void Can_CheckPayload(uint32_t pass, uint32_t length)
{
    uint8_t bytes[64];
    for (uint32_t i = 0u; i < length; ++i)
    {
        bytes[i] = (uint8_t)(pass * 29u + length + i * 11u);
    }
    if (ss_driver_fdcan_send_try(SS_DEVICE_FDCAN1, 0x123u, bytes, length) != SS_OK)
    {
        Can_Fail(100u + length);
    }
    SsCanFdPayload rx;
    const SsTick start = ss_kernel_time_now();
    SsResult result;
    do
    {
        if (ss_kernel_time_sleep(1u) != SS_OK) { Can_Fail(1u); }
        result = ss_driver_fdcan_receive_try(SS_DEVICE_FDCAN1, 0x123u, &rx);
    } while (result == SS_WOULD_BLOCK && ss_kernel_time_now() - start < 10u);
    if (result != SS_OK || rx.length != length) { Can_Fail(200u + length); }
    for (uint32_t i = 0u; i < 64u; ++i)
    {
        if (rx.data[i] != (i < length ? bytes[i] : 0u)) { Can_Fail(300u + length); }
    }
}

void Can_Run(void)
{
    static const uint8_t lengths[] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64};
    s_bench_report.magic = UINT32_C(0x53534631);
    s_bench_report.version = 1u;
    uint8_t invalid[9] = {0};
    if (ss_driver_fdcan_send_try(SS_DEVICE_FDCAN1, 0x123u, invalid, 9u) != SS_INVALID ||
        ss_driver_fdcan_send_try(SS_DEVICE_FDCAN1, 0x124u, invalid, 1u) != SS_DENIED)
    {
        Can_Fail(2u);
    }
    uint32_t pass = 0u;
    for (;;)
    {
        uint32_t start;
        uint32_t stop;
        uint32_t value;
        if (ss_driver_timer_read(SS_DEVICE_TIM1, &start) != SS_OK ||
            ss_driver_can_send(SS_DEVICE_FDCAN1, 0x123u, ~pass) != SS_OK ||
            ss_kernel_time_sleep(2u) != SS_OK ||
            ss_driver_can_receive_try(SS_DEVICE_FDCAN1, 0x123u, &value) != SS_OK ||
            value != ~pass ||
            ss_driver_timer_read(SS_DEVICE_TIM1, &stop) != SS_OK || stop == start)
        {
            Can_Fail(3u);
        }
        for (uint32_t i = 0u; i < sizeof(lengths); ++i)
        {
            Can_CheckPayload(pass, lengths[i]);
        }
        ++pass;
        s_bench_report.rounds = pass;
        s_bench_report.ticks = ss_kernel_time_now();
        s_bench_report.frames = pass * 17u;
        s_bench_report.checks = UINT32_C(0x7ffff);
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = pass;
    }
}
