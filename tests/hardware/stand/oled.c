/* SSD1306 command only. No panel initialization, display RAM or power-on. */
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
    uint32_t address;
    uint32_t command;
    uint32_t commit;
} OledReport;

static volatile OledReport s_bench_report;

void Oled_TurnOff(void)
{
    const uint32_t address = 0x3cu;
    const uint32_t command = 0xaeu;
    s_bench_report.magic = UINT32_C(0x53534f31);
    s_bench_report.version = 1u;
    s_bench_report.address = address;
    s_bench_report.command = command;
    SsResult result = ss_kernel_time_sleep(100u);
    if (result == SS_OK)
    {
        result = ss_driver_i2c_write(SS_DEVICE_I2C2, address, 0u, command);
    }
    s_bench_report.failure = (uint32_t)result;
    uint32_t rounds = 0u;
    for (;;)
    {
        ++rounds;
        s_bench_report.rounds = rounds;
        s_bench_report.ticks = ss_kernel_time_now();
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = rounds;
        result = ss_kernel_time_sleep(20u);
        if (result != SS_OK)
        {
            s_bench_report.failure = (uint32_t)result;
            for (;;) { }
        }
    }
}
