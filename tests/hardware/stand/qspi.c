/* LXB743ZI-P1. ID plus the first SFDP parameter header and density only. */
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
    uint32_t jedec;
    uint32_t signature;
    uint32_t commit;
    uint32_t header;
    uint32_t parameter;
    uint32_t pointer;
    uint32_t density;
} FlashReport;

static volatile FlashReport s_bench_report;

static SsResult Flash_CheckIdentity(void)
{
    uint32_t value = 0u;
    for (uint32_t n = 0u; n < 3u; ++n)
    {
        const SsResult result = ss_driver_qspi_identify(SS_DEVICE_QUADSPI, 0u, &value);
        if (result != SS_OK) { return result; }
        if ((n != 0u && value != s_bench_report.jedec) ||
            value == 0u || value == 0xffffffu)
        {
            return SS_IO;
        }
        s_bench_report.jedec = value;
    }
    uint32_t words[4];
    for (uint32_t n = 0u; n < 4u; ++n)
    {
        const SsResult result = ss_driver_qspi_identify(SS_DEVICE_QUADSPI, n + 1u, &words[n]);
        if (result != SS_OK) { return result; }
    }
    s_bench_report.signature = words[0];
    s_bench_report.header = words[1];
    s_bench_report.parameter = words[2];
    const uint32_t offset = words[3] & 0x00ffffffu;
    s_bench_report.pointer = offset;
    if (words[0] != UINT32_C(0x50444653) || (words[2] & 0xffu) != 0u ||
        (words[2] >> 24) < 2u || (words[3] >> 24) != 0xffu ||
        (offset & 3u) != 0u || offset < 16u || offset > 248u)
    {
        return SS_UNSUPPORTED;
    }
    const SsResult result = ss_driver_qspi_identify(SS_DEVICE_QUADSPI, offset / 4u + 2u, &value);
    if (result == SS_OK) { s_bench_report.density = value; }
    return result;
}

void Flash_ReadIdentity(void)
{
    s_bench_report.magic = UINT32_C(0x53535131);
    s_bench_report.version = 1u;
    SsResult result = ss_kernel_time_sleep(100u);
    if (result == SS_OK) { result = Flash_CheckIdentity(); }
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
