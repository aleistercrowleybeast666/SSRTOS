/* Two independently compiled application oracles. No claim about the SD host
 * or CPU is derived from the stubs. All substitutions are in a temporary copy. */
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <inttypes.h>

static int s_case;

#ifdef CARD_HOST

static void Oracle_Trap(void);
#include "subject.c"

static uint32_t s_phase;
static uint32_t s_reads;
static uint32_t s_active;
static uint32_t s_cancel;
static uint32_t s_timeout;
static uint32_t s_fault;
static uint32_t s_digest;
static SsTick s_begin;
static SsTick s_tick = UINT32_MAX - 3050u;

static void Oracle_Trap(void)
{
    assert(s_read_marker.commit == 0u);
    assert(s_active == 6u && s_phase == 6u && s_cancel == 1u && s_timeout == 1u);
    s_active = 0u;
    s_fault = 1u;
}

SsTick ss_kernel_time_now(void) { return s_tick++; }

SsResult ss_kernel_job_complete(void)
{
    s_tick += 500u;
    return s_case == 11 ? SS_STATE : SS_OK;
}

SsResult ss_kernel_fault_read(uint32_t age, SsFault *fault)
{
    assert(age == 0u);
    if (s_fault == 0u) { return SS_EMPTY; }
    *fault = (SsFault){.app = 1u, .generation = s_case == 10 ? 2u : 1u, .kind = 6u};
    return SS_OK;
}

SsResult ss_app_port_write(SsId port, uint32_t data, SsDelivery *report)
{
    assert(report && (port == SS_PORT_TRIAL || port == SS_PORT_DIGEST));
    if (s_case == 5) { return SS_DENIED; }
    if (port == SS_PORT_DIGEST)
    {
        if (!s_phase) { s_digest = data; }
        assert(data == ((s_phase & 1u) ? 0u : s_digest));
    }
    else
    {
        assert(data == ++s_phase);
    }
    return SS_OK;
}

SsResult ss_driver_media_try(SsId device, uint32_t code, uint32_t address, uint8_t *buffer)
{
    assert(device == SS_STORAGE_DEVICE && (code & 255u) == SS_MEDIA_READ);
    if (address != 0u)
    {
        assert(address == 1u && code == SS_MEDIA_READ);
        return s_case == 1 ? SS_OK : SS_DENIED;
    }
    if (code == SS_MEDIA_READ)
    {
        assert(buffer == NULL && s_active == 0u);
        if (s_case == 2) { return SS_BUSY; }
        s_active = ++s_reads;
        s_begin = s_tick;
        return SS_WOULD_BLOCK;
    }
    if (code == (SS_MEDIA_READ | SS_MEDIA_CANCEL))
    {
        assert(s_read_marker.commit == 0u);
        assert(s_active == 2u && !buffer && (s_tick - s_begin) < 2000u);
        ++s_cancel;
        s_active = 0u;
        return s_case == 6 ? SS_FAULT : SS_OK;
    }
    assert(code == (SS_MEDIA_READ | SS_MEDIA_POLL) && buffer);
    if (!s_active) { return s_case == 8 ? SS_OK : SS_STALE; }
    if (s_case == 3) { return SS_FAULT; }
    if (s_case == 4) { return SS_WOULD_BLOCK; }
    if (s_active & 1u)
    {
        for (uint32_t n = 0u; n < 512u; ++n) { buffer[n] = (uint8_t)(5u + n * 13u); }
        s_active = 0u;
        return SS_OK;
    }
    if (s_tick - s_begin >= 2000u)
    {
        assert(s_read_marker.commit == 0u);
        assert(s_active == 4u);
        s_active = 0u;
        ++s_timeout;
        return s_case == 7 ? SS_OK : SS_TIMEOUT;
    }
    assert(s_read_marker.commit == (UINT32_C(0x57450000) | s_active));
    if (s_case == 9) { buffer[511] = 4u; }
    return SS_WOULD_BLOCK;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    s_case = atoi(argv[1]);
    uint8_t block[512];
    CardTrialResult r = Card_Exercise(block);
    if (s_fault)
    {
        assert(r == CARD_PRIOR);
        r = Card_Exercise(block);
    }
    if (!s_case)
    {
        assert(s_phase == 7u && s_fault && s_cancel == 1u && s_timeout == 1u && s_reads == 7u);
        assert(s_read_marker.phase == 7u && s_read_marker.inverse == ~7u);
    }
    printf("%u %" PRIu32 "\n", (unsigned)r, s_digest);
    return 0;
}

#else

#include "subject.c"

static uint32_t s_round = 1u;
static uint32_t s_logs;
static uint32_t s_started;

SsTick ss_kernel_time_now(void) { return (s_round - 1u) * 500u; }

SsResult ss_kernel_job_complete(void)
{
    if (s_link_report.commit)
    {
        const TrialReport report = s_link_report;
        uint32_t words[19];
        _Static_assert(sizeof(report) == sizeof(words), "report layout");
        memcpy(words, &report, sizeof(words));
        for (uint32_t i = 0u; i < 19u; ++i) { printf("%" PRIu32 " ", words[i]); }
        puts("");
        exit(0);
    }
    ++s_round;
    assert(s_round <= 28u);
    return SS_OK;
}

SsResult ss_driver_media_try(SsId device, uint32_t code, uint32_t address, uint8_t *buffer)
{
    assert(!device && code == SS_MEDIA_READ && !address && !buffer);
    return s_case == 1 ? SS_OK : SS_DENIED;
}

SsResult ss_kernel_thread_budget(SsBudget *budget)
{
    *budget = (SsBudget){.missed_deadlines = s_case == 10 ? 1u : 0u};
    return s_case == 2 ? SS_FAULT : SS_OK;
}

SsResult ss_app_status(SsId app, SsAppStatus *state)
{
    assert(app == SS_APP_CARD);
    *state = (SsAppStatus){.generation = 1u + s_started, .faults = s_round >= 19u ? 1u : 0u,
        .phase = s_round >= 19u && !s_started ? SS_APP_STOPPED : SS_APP_RUNNING};
    return s_case == 4 ? SS_STALE : SS_OK;
}

SsResult ss_kernel_fault_read(uint32_t age, SsFault *fault)
{
    assert(!age && s_round >= 19u);
    *fault = (SsFault){.app = SS_APP_CARD, .kind = 6u, .status = 0x10000u, .generation = 1u, .pc = 0x08001234u};
    return s_case == 5 ? SS_EMPTY : SS_OK;
}

SsResult ss_app_start(SsId app)
{
    assert(app == SS_APP_CARD && s_round == 20u && !s_started);
    s_started = 1u;
    return s_case == 6 ? SS_DENIED : SS_OK;
}

SsResult ss_app_port_read_try(SsId port, SsSample *sample)
{
    sample->generation = 1u + s_started;
    if (port == SS_PORT_COUNT) { sample->value = s_case == 11 ? 0u : s_logs; }
    else if (port == SS_PORT_DIGEST) { sample->value = s_case == 8 && s_round == 10u ? 2u : 1u; }
    else
    {
        assert(port == SS_PORT_TRIAL);
        sample->value = s_round < 8u ? 1u : s_round < 10u ? 2u : s_round < 11u ? 3u :
                        s_round < 16u ? 4u : s_round < 17u ? 5u : s_round < 19u ? 6u : 7u;
        if (s_case == 7) { ++sample->generation; }
        if (s_case == 9 && s_round == 2u) { sample->value = 2u; }
    }
    return SS_OK;
}

SsDiagnosticResult ss_service_diagnostics_submit_try(SsDiagnosticLane lane, SsDiagnosticCounters *counters,
    uint32_t code, const void *data, uint32_t length)
{
    (void)lane;
    assert(counters && code == s_round && data && length == sizeof(uint32_t));
    ++s_logs;
    return s_case == 3 ? SS_DIAGNOSTIC_FULL : SS_DIAGNOSTIC_OK;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    s_case = atoi(argv[1]);
    Control_Run();
    return 1;
}
#endif
