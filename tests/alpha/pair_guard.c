/* Exercise the exact generated control and audit callbacks with the C SDK,
 * bounded host queues and a volatile mock. No controller access. */
#include "test_ports.inc"
#include "generated.inc"
#include <stdlib.h>

static uint8_t s_nor[8192];
static uint32_t s_pending, s_location, s_calls, s_writes, s_write_tail;
static SsResult s_abort_result;
static const SsMediaExtent s_files[] = {{6u, 1u}, {7u, 1u}};
static SsMediaVolume s_volume = {.files = s_files, .count = 2u};
static SsDiagnosticCounters s_submitted[2];

SsResult ss_driver_media_try(SsId device, uint32_t code, uint32_t address, uint8_t *block)
{
    assert(device == SS_STORAGE_DEVICE && address % 32u == 0u);
    assert(address >= 24576u && address < 32768u);
    const uint32_t at = address - 24576u;
    const uint32_t action = code & 255u;
    ++s_calls;
    assert(action == SS_MEDIA_READ || action == SS_MEDIA_PROGRAM);
    if ((code & SS_MEDIA_CANCEL) != 0u)
    {
        assert(s_pending == action && at == s_location && block == NULL);
        s_pending = 0u;
        return s_abort_result;
    }
    if ((code & SS_MEDIA_POLL) != 0u)
    {
        assert(s_pending == action && at == s_location);
        if (action == SS_MEDIA_READ) { memcpy(block, &s_nor[at], 32u); }
        else { assert(block == NULL); }
        s_pending = 0u;
        return SS_OK;
    }
    assert(s_pending == 0u);
    if (action == SS_MEDIA_PROGRAM)
    {
        if (at == 32u && s_write_tail != 0u) { return SS_IO; }
        for (uint32_t i = at; i < at + 32u; ++i) { assert(s_nor[i] == 0xffu); }
        memcpy(&s_nor[at], block, 32u);
        ++s_writes;
    }
    else { assert(block == NULL); }
    s_location = at;
    s_pending = action;
    return SS_WOULD_BLOCK;
}

static void Pair_Log(uint32_t file)
{
    const SsDiagnosticLane lane = file == 0u ? (SsDiagnosticLane){5u, SS_DIAGNOSTIC_LOG}
                                             : (SsDiagnosticLane){4u, SS_DIAGNOSTIC_FAULT};
    assert(ss_service_diagnostics_submit_try(lane, &s_submitted[file], s_tick, NULL, 0u)
        == SS_DIAGNOSTIC_OK);
}

static SsStorageResult Pair_Step(void)
{
    const uint32_t before = s_calls;
    const SsStorageResult result = ss_service_store_advance_try(Audit_Append, &s_volume);
    assert(s_calls - before <= 1u);
    return result;
}

static SsStorageResult Pair_Record(uint32_t file)
{
    Pair_Log(file);
    for (uint32_t i = 0u; i < 30u; ++i)
    {
        const SsStorageResult r = Pair_Step();
        if (r != SS_STORAGE_WAIT) { return r; }
    }
    assert(0);
    return SS_STORAGE_STATE;
}

static void Pair_CheckJournal(uint32_t mode)
{
    if (mode == 0u)
    {
        for (uint32_t n = 0u; n < 64u; ++n) { assert(Pair_Record(0u) == SS_STORAGE_OK); }
        assert(s_writes == 128u);
    }
    else if (mode < 3u) /* Fresh application, retained marker in either half. */
    {
        s_nor[mode * 32u - 1u] = 0u;
        assert(Pair_Record(0u) == SS_STORAGE_NO_SPACE);
        assert(s_writes == 0u && s_nor[mode * 32u - 1u] == 0u);
    }
    else if (mode == 3u)
    {
        s_write_tail = 1u;
        assert(Pair_Record(0u) == SS_STORAGE_IO);
        SsStoreStats stats;
        assert(ss_service_store_stats(0u, &stats) == SS_STORAGE_OK);
        assert(s_writes == 1u && stats.partial == 1u && stats.written == 0u);
    }
    else
    {
        Pair_Log(0u);
        const uint32_t steps = mode == 9u ? 1u : mode - 3u;
        if (mode == 9u) { s_abort_result = SS_FAULT; }
        for (uint32_t i = 0u; i < steps; ++i) { assert(Pair_Step() == SS_STORAGE_WAIT); }
        s_tick += SS_STORAGE_TIMEOUT_TICKS;
        assert(Pair_Step() == (mode == 9u ? SS_STORAGE_QUARANTINED : SS_STORAGE_TIMEOUT));
        assert(s_pending == 0u && s_writes == 0u);
        if (mode == 9u)
        {
            const uint32_t before = s_calls;
            assert(Pair_Record(1u) == SS_STORAGE_QUARANTINED && s_calls == before);
            return;
        }
    }
    const uint32_t before = s_calls;
    for (uint32_t n = 0u; n < 65u; ++n) { assert(Pair_Record(0u) == SS_STORAGE_NO_SPACE); }
    assert(s_calls == before);
    const uint32_t writes = s_writes;
    assert(Pair_Record(1u) == SS_STORAGE_OK && s_writes == writes + 2u);
}

static void Pair_CheckClient(uint32_t mode)
{
    SsStorageClient client;
    const SsStorageLink link = {0u, 1u, 5000u, 1u};
    uint32_t success = 0u, errors = 0u;
    assert(ss_service_storage_open(&client, link) == SS_STORAGE_OK);
    Control_Sample(&client, &success, &errors);
    assert(s_ports[0].full == 0u);
    ++s_tick;
    if (mode == 16u) { s_ports[0].full = 1u; }
    Control_Sample(&client, &success, &errors);
    if (mode == 16u) { s_ports[0].full = 0u; }
    else
    {
        assert(s_ports[0].full == 1u && client.active != 0u);
        s_ports[0].full = 0u;
        SsStorageReply reply = {.ticket = 1u, .issued = s_tick, .accepted = s_tick, .length = 1u};
        SsDelivery sent;
        if (mode == 10u) { s_tick += link.timeout_ticks; }
        else
        {
            if (mode == 11u || mode == 12u)
            {
                reply.status = mode == 11u ? SS_STORAGE_OFFLINE : SS_STORAGE_QUARANTINED;
                reply.length = 0u;
            }
            assert(ss_app_port_write_bytes(1u, &reply, 64u, &sent) == SS_OK);
        }
        Control_Sample(&client, &success, &errors);
        if (mode >= 13u)
        {
            assert(success == 1u && s_ports[0].full == 1u);
            SsStorageRequest request;
            memcpy(&request, s_ports[0].data, sizeof(request));
            assert(request.op.action == SS_STORAGE_READ);
            s_ports[0].full = 0u;
            reply.ticket = 2u;
            reply.data[0] = (uint8_t)(mode == 14u);
            if (mode == 15u) { s_tick += link.timeout_ticks; }
            else { assert(ss_app_port_write_bytes(1u, &reply, 64u, &sent) == SS_OK); }
            Control_Sample(&client, &success, &errors);
        }
    }
    assert(client.active == 0u && s_ports[0].full == 0u);
    for (uint32_t n = 0u; n < 500u; ++n)
    {
        ++s_tick;
        Control_Sample(&client, &success, &errors);
        assert(client.active == 0u && s_ports[0].full == 0u);
    }
    assert((mode == 13u && success == 2u && errors == 0u) || (mode != 13u && errors == 1u));
    assert(Pair_Record(1u) == SS_STORAGE_OK);
}

/* Regression control. Reuse the unmodified RAM client on the same queue.
 * It submits again in the call that observes the ambiguous timeout. */
static void Pair_ShowPreviousTimeout(void)
{
    SsStorageClient client;
    const SsStorageLink link = {0u, 1u, 5000u, 1u};
    uint32_t success = 0u, errors = 0u;
    assert(ss_service_storage_open(&client, link) == SS_STORAGE_OK);
    ++s_tick;
    Control_RamSample(&client, &success, &errors);
    assert(s_ports[0].full == 1u && client.ticket == 1u);
    s_ports[0].full = 0u;
    s_tick += link.timeout_ticks;
    Control_RamSample(&client, &success, &errors);
    SsStorageRequest next;
    memcpy(&next, s_ports[0].data, sizeof(next));
    assert(s_ports[0].full == 1u && client.ticket == 2u && errors == 1u);
    assert(next.op.action == SS_STORAGE_WRITE && next.op.offset == 0u);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    const uint32_t mode = (uint32_t)strtoul(argv[1], NULL, 10);
    assert(mode <= 17u);
    memset(s_nor, 0xff, sizeof(s_nor));
    if (mode < 10u) { Pair_CheckJournal(mode); }
    else if (mode < 17u) { Pair_CheckClient(mode); }
    else { Pair_ShowPreviousTimeout(); }
    return 0;
}
