/* The peer checks that the sender made progress in every frame. It has
 * no device grant and cannot collect a sender's ticket or drain its FIFO. */
#include "ss_app.h"
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "stand_plan.h"

typedef struct
{
    uint32_t magic, version, failure, rounds, ticks, records, scenario, commit;
    uint32_t pulse, completed_tx, empty_rx, denied_rx, spi_generation, denied_spi;
    uint32_t peak_svc_counts, counts_per_tick, end_commit;
} SteppedReport;

_Static_assert(sizeof(SteppedReport) == 17u * sizeof(uint32_t), "stepped SWD ABI");

static volatile SteppedReport s_bench_report;

static _Noreturn void Supervisor_Fail(uint32_t reason)
{
    s_bench_report.failure = reason;
    for (;;) { (void)ss_kernel_job_complete(); }
}

static uint32_t Supervisor_ReadWord(void)
{
    SsSample sample;
    if (ss_app_port_read_try(SS_PORT_FEED, &sample) != SS_OK || sample.generation != 1u)
    {
        Supervisor_Fail(101u);
    }
    return sample.value;
}

static void Supervisor_CheckWorker(uint32_t round)
{
    SsAppStatus status;
    SsSample unused;
    const uint32_t pulse = Supervisor_ReadWord();
    if ((pulse & UINT32_C(0x80000000)) != 0u) { Supervisor_Fail(pulse); }
    if (pulse != round) { Supervisor_Fail(102u); }
    const uint32_t generation = Supervisor_ReadWord();
    const uint32_t peak = Supervisor_ReadWord();
    const uint32_t counts = Supervisor_ReadWord();
    if (ss_app_port_read_try(SS_PORT_FEED, &unused) != SS_EMPTY ||
        ss_app_status(SS_PEER_WORKER, &status) != SS_OK ||
        status.phase != SS_APP_RUNNING || status.generation != 1u || status.faults != 0u)
    {
        Supervisor_Fail(103u);
    }
    s_bench_report.pulse = pulse;
    s_bench_report.completed_tx = pulse - 1u;
    s_bench_report.empty_rx = pulse;
    s_bench_report.spi_generation = generation;
    if (peak > s_bench_report.peak_svc_counts) { s_bench_report.peak_svc_counts = peak; }
    s_bench_report.counts_per_tick = counts;
}

static void Supervisor_CheckDenials(void)
{
    SsDriverPacket packet = { .length = UINT32_MAX };
    if (ss_driver_uart_read_try(STAND_UART_ID, &packet) != SS_DENIED ||
        packet.length != UINT32_MAX)
    {
        Supervisor_Fail(111u);
    }
    ++s_bench_report.denied_rx;
#ifdef STAND_SPI_ID
    const uint32_t token = s_bench_report.spi_generation;
    SsBusRequest request = { .tx_length = 1u, .rx_length = 1u };
    if (token == 0u || ss_driver_spi_start(STAND_SPI_ID, 0u, &request, 4u) != SS_DENIED ||
        ss_driver_bus_poll_try(STAND_SPI_ID, token, &packet) != SS_STALE ||
        ss_driver_bus_cancel(STAND_SPI_ID, token) != SS_STALE ||
        request.generation != 0u || packet.length != UINT32_MAX)
    {
        Supervisor_Fail(112u);
    }
    ++s_bench_report.denied_spi;
#endif
}

void Supervisor_Run(void)
{
    s_bench_report.magic = UINT32_C(0x53534931);
    s_bench_report.version = 1u;
    s_bench_report.scenario = 10u;
    for (uint32_t round = 1u; ; ++round)
    {
        s_bench_report.commit = 0u;
        s_bench_report.end_commit = 0u;
        __asm__ volatile("dmb" ::: "memory");
        Supervisor_CheckWorker(round);
        Supervisor_CheckDenials();
        s_bench_report.rounds = round;
        s_bench_report.ticks = ss_kernel_time_now();
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.end_commit = round;
        __asm__ volatile("dmb" ::: "memory");
        s_bench_report.commit = round;
        if (ss_kernel_job_complete() != SS_OK) { Supervisor_Fail(121u); }
    }
}
