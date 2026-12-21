#include "ss_config.h"
#include "ss_kernel.h"
#include "ssd1306.h"

typedef struct
{
    uint32_t magic, version, failure, rounds, ticks, address, contrast, commit;
    uint32_t transfers, data_bytes, nonzero, opened, closed, off_status, end_commit;
} DisplayReport;

_Static_assert(sizeof(DisplayReport) == 60u, "SWD layout");
static volatile DisplayReport s_bench_report;

void Panel_Run(void)
{
    Ssd1306Panel panel = {.controller = SS_DEVICE_DISPLAY, .address = 0x3cu, .last_off = SS_STATE};
    s_bench_report.magic = UINT32_C(0x53534f32);
    s_bench_report.version = 2u;
    SsResult result = ss_kernel_time_sleep(100u);
    if (result == SS_OK) { result = Ssd1306_ShowOnce(&panel); }
    s_bench_report.failure = (uint32_t)result;
    s_bench_report.address = panel.address;
    s_bench_report.contrast = 1u;
    s_bench_report.transfers = panel.transfers;
    s_bench_report.data_bytes = panel.data_bytes;
    s_bench_report.nonzero = panel.nonzero;
    s_bench_report.opened = panel.opened;
    s_bench_report.closed = panel.closed;
    s_bench_report.off_status = (uint32_t)panel.last_off;
    for (uint32_t round = 1u; ; ++round)
    {
        s_bench_report.commit = 0u;
        s_bench_report.end_commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.rounds = round;
        s_bench_report.ticks = ss_kernel_time_now();
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.end_commit = round;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = round;
        result = ss_kernel_time_sleep(20u);
        if (result != SS_OK)
        {
            s_bench_report.failure = (uint32_t)result;
            for (;;) { }
        }
    }
}
