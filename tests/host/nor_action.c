/* Host-only state machine. No physical MMIO. */
#include <assert.h>
#include <stdio.h>
#include "action.h"
#include "ss_kernel.h"

typedef struct
{
    uint32_t latch, changed, busy, waits, settings, reset, failure;
} NorStub;

static NorStub s_device;

SsResult ss_kernel_time_sleep(SsTick ticks)
{
    assert(ticks == 1u);
    ++s_device.waits;
    return s_device.failure == 9u ? SS_CONTEXT : SS_OK;
}

SsResult Nor_ReadStatus(NorReport *report)
{
    if (s_device.busy != 0u)
    {
        --s_device.busy;
        return SS_BUSY;
    }
    report->status1 = s_device.latch | (s_device.failure == 1u ? 4u : 0u);
    report->status2 = s_device.failure == 2u ? 0x42u : 2u;
    report->status3 = s_device.failure == 3u ? 0x64u : 0x60u;
    return s_device.failure == 4u ? SS_IO : SS_OK;
}

SsResult Nor_SetLatch(uint32_t enabled)
{
    assert(enabled <= 1u);
    if (enabled == 0u)
    {
        ++s_device.reset;
        s_device.latch = 0u;
        return SS_OK;
    }
    assert(!s_device.settings && !s_device.changed);
    ++s_device.settings;
    s_device.latch = s_device.failure == 5u ? 0u : 2u;
    return SS_OK;
}

SsResult Nor_ChangeSector(void)
{
    assert(s_device.settings == 1u && s_device.latch == 2u && s_device.changed == 0u);
    ++s_device.changed;
    if (s_device.failure == 6u) { return SS_TIMEOUT; }
    if (s_device.failure != 7u) { s_device.latch = 0u; }
    s_device.busy = s_device.failure == 8u ? 1000u : 3u;
    return SS_OK;
}

static NorReport Nor_MakeReport(void)
{
    return (NorReport){.offset = NOR_BASE, .bytes_read = NOR_BYTES,
        .before = NOR_STAGE == 1 ? NOR_BLANK : NOR_MARKED, .jedec = 0xef4017u,
        .signature = 0x50444653u, .density = 0x03ffffffu, .parameter = 0xfff920e5u};
}

int main(void)
{
    NorReport report = Nor_MakeReport();
    uint32_t *checks[] = {&report.offset, &report.before, &report.bytes_read, &report.jedec, &report.signature,
                          &report.density, &report.parameter, &report.stage, &report.programs, &report.erases};
    for (size_t n = 0u; n < sizeof(checks) / sizeof(checks[0]); ++n)
    {
        *checks[n] ^= 1u;
        assert(Nor_RunAction(&report) == SS_DENIED && !s_device.settings);
        report = Nor_MakeReport();
    }
    for (uint32_t failure = 0u; failure <= 9u; ++failure)
    {
        s_device = (NorStub){.failure = failure};
        report = Nor_MakeReport();
        const SsResult status = Nor_RunAction(&report);
        assert(s_device.latch == 0u);
        assert((status == SS_OK) == (failure == 0u));
        if (failure == 0u)
        {
            assert(s_device.changed == 1u && s_device.waits == 3u && report.stage == NOR_STAGE);
            assert(report.programs == (NOR_STAGE == 1) && report.erases == (NOR_STAGE == 2));
            assert(Nor_RunAction(&report) == SS_DENIED);
        }
        if (failure >= 1u && failure <= 4u) { assert(s_device.settings == 0u); }
        if (failure == 5u) { assert(!s_device.changed); }
        if (failure == 6u || failure == 7u) { assert(s_device.reset == 1u); }
        if (failure == 8u) { assert(s_device.waits == 800u && status == SS_TIMEOUT); }
        if (failure == 9u) { assert(s_device.waits == 1u && status == SS_CONTEXT); }
    }
    printf("PASS fixed NOR stage %u, identity, state, status, latch, timeout and restart checks\n",
           (unsigned)NOR_STAGE);
    return 0;
}
