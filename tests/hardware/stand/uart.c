/* PA9 TX, PA10 RX, 115200 8N1. No host command processing. */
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
    uint32_t submitted;
    uint32_t checks;
    uint32_t commit;
} SerialReport;

static volatile SerialReport s_bench_report;

static _Noreturn void Serial_Fail(uint32_t reason)
{
    s_bench_report.failure = reason;
    for (;;) { (void)ss_kernel_time_sleep(100u); }
}

void Serial_Run(void)
{
    static const char message[] = "SSRTOS UART1 HSI\r\n";
    s_bench_report.magic = UINT32_C(0x53535531);
    s_bench_report.version = 1u;
    uint32_t count = 0u;
    while (count < 200u)
    {
        const SsTick start = ss_kernel_time_now();
        for (size_t i = 0u; i < sizeof(message) - 1u; ++i)
        {
            SsResult result;
            do
            {
                result = ss_driver_uart_send_try(SS_DEVICE_USART1, (uint32_t)message[i]);
            } while (result == SS_WOULD_BLOCK && ss_kernel_time_now() - start < 50u);
            if (result != SS_OK) { Serial_Fail(1u); }
        }
        ++count;
        s_bench_report.rounds = count;
        s_bench_report.ticks = ss_kernel_time_now();
        s_bench_report.submitted = count * (sizeof(message) - 1u);
        s_bench_report.checks = 115200u;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = count;
        if (ss_kernel_time_sleep(200u) != SS_OK) { Serial_Fail(2u); }
    }
    for (;;) { (void)ss_kernel_time_sleep(1000u); }
}
