/* Diagnostic only. Same F4-B project, time and access limits as the relay.
 * Keep the result of every request. Never read or change GPIO configuration. */
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

#define OLED_REQUESTS 6u

typedef struct
{
    uint32_t bytes, started, elapsed, polls, generation;
    int32_t begin, result, cancel;
} DisplayStep;

typedef struct
{
    uint32_t magic, count, commit;
    DisplayStep step[OLED_REQUESTS];
} DisplayProbe;

static volatile DisplayProbe s_display;

static SsResult Display_Observe(SsBusRequest *request, volatile DisplayStep *step)
{
    step->bytes = request->tx_length;
    step->started = ss_kernel_time_now();
    const SsResult result = ss_driver_i2c_start(SS_DEVICE_I2C2, 0x3cu, request, 6u);
    step->begin = result;
    if (result != SS_OK) { return result; }
    step->generation = request->generation;
    SsDriverPacket data;
    for (uint32_t i = 1u; i <= 96u; ++i)
    {
        const SsResult status = ss_driver_bus_poll_try(SS_DEVICE_I2C2, request->generation, &data);
        step->polls = i;
        if (status == SS_OK) { return data.length == 0u ? SS_OK : SS_IO; }
        if (status != SS_WOULD_BLOCK) { return status; }
    }
    step->cancel = ss_driver_bus_cancel(SS_DEVICE_I2C2, request->generation);
    return SS_WOULD_BLOCK;
}

void Bridge_Run(void)
{
    const SsBusRequest full = { .tx_length = 13u, .data = {0u, 0xaeu, 0x20u, 2u, 0xb0u, 0u,
                                0x10u, 0x81u, 1u, 0x8du, 0x14u, 0xa4u, 0xafu} };
    SsBusRequest sequence[OLED_REQUESTS] = {
        full, full,
        { .tx_length = 9u, .data = {0u, 0xaeu, 0x20u, 2u, 0xb0u, 0u, 0x10u, 0x81u, 1u} },
        { .tx_length = 5u, .data = {0u, 0x8du, 0x14u, 0xa4u, 0xafu} },
        { .tx_length = 3u, .data = {0x40u, 0x01u, 0x02u} },
        { .tx_length = 2u, .data = {0u, 0xaeu} }
    };
    s_display.magic = UINT32_C(0x44535031);
    for (uint32_t i = 0u; i < OLED_REQUESTS; ++i)
    {
        volatile DisplayStep *step = &s_display.step[i];
        step->result = Display_Observe(&sequence[i], step);
        step->elapsed = ss_kernel_time_now() - step->started;
        s_display.count = i + 1u;
        if (ss_kernel_job_complete() != SS_OK) { break; }
    }
    __asm__ volatile("dmb" ::: "memory");
    s_display.commit = UINT32_C(0x44535045);
    for (;;) { (void)ss_kernel_job_complete(); }
}
