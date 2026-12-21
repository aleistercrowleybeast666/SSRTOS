/* Local v1 ports with one slot each. The real Fabric and MPU run separately
 * in the multiboard_demo integration tests. */
#include "ss_storage.h"
#include "ss_diagnostics.h"
#include "ss_kernel.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef struct
{
    uint8_t data[64];
    SsRecordInfo info;
    unsigned full;
} Slot;

static Slot s_ports[5];
static SsTick s_now;
static uint32_t s_transfers;
static const SsStorageLink s_link = {0u, 1u, 10u, 1u};

SsTick ss_kernel_time_now(void) { return s_now; }

SsResult ss_app_port_write_bytes(SsId port, const void *data, uint32_t bytes, SsDelivery *report)
{
    assert(port < 5u && bytes == sizeof(s_ports[0].data));
    Slot *slot = &s_ports[port];
    if (slot->full != 0u) { return SS_FULL; }
    memcpy(slot->data, data, bytes);
    slot->info.tick_low = s_now;
    slot->info.generation = 1u;
    slot->info.schema_version = 1u;
    ++slot->info.sequence;
    slot->full = 1u;
    report->delivered = 1u;
    report->failed = 0u;
    report->first_error = SS_OK;
    return SS_OK;
}

SsResult ss_app_port_read_bytes_try(SsId port, void *data, uint32_t bytes, SsRecordInfo *info)
{
    assert(port < 5u && bytes == sizeof(s_ports[0].data));
    Slot *slot = &s_ports[port];
    if (!slot->full) { return SS_EMPTY; }
    memcpy(data, slot->data, bytes);
    *info = slot->info;
    slot->full = 0u;
    return SS_OK;
}

static SsStorageResult Volume_Transfer(void *context, const SsStorageOp *op,
                                       uint8_t output[SS_STORAGE_BYTES])
{
    ++s_transfers;
    return ss_service_storage_memory(context, op, output);
}

static void Storage_CheckFiles(void)
{
    uint8_t bytes[32] = {0}, out[32] = {0};
    const uint8_t intro[] = {0x61u, 0u, 0x62u};
    const SsStorageFile files[] = {{.ram = bytes, .size = sizeof(bytes)}, {.rom = intro, .size = 3u}};
    SsStorageVolume volume = {files, 2u};
    SsStorageServer server = {.link = s_link};
    SsStorageClient client;
    SsStorageReply reply;
    SsStorageOp op = {.action = SS_STORAGE_WRITE, .length = 32u, .data = {9u}};
    op.data[31] = 66u;
    s_now = UINT32_MAX - 2u;
    assert(ss_service_storage_open(&client, s_link) == SS_STORAGE_OK);
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_WAIT);
    ++s_now;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_BUSY);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_WAIT);
    s_ports[1].full = 1u;
    s_now = 0u;
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_FULL);
    assert(bytes[0] == 9u && bytes[31] == 66u);
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_FULL);
    s_ports[1].full = 0u;
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_OK);
    assert(s_transfers == 1u);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_OK);
    assert(reply.length == 32u && reply.data[0] == 0u && !server.pending);
    op.action = SS_STORAGE_READ;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_OK);
    assert(memcmp(reply.data, bytes, sizeof(bytes)) == 0);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_STATE);
    op.file = 1u;
    op.length = 3u;
    assert(ss_service_storage_memory(&volume, &op, out) == SS_STORAGE_OK);
    assert(memcmp(out, intro, 3u) == 0);
    op.action = SS_STORAGE_WRITE;
    assert(ss_service_storage_memory(&volume, &op, out) == SS_STORAGE_DENIED);
    op.file = 2u;
    assert(ss_service_storage_memory(&volume, &op, out) == SS_STORAGE_NOT_FOUND);
    op.file = 0u;
    op.offset = 30u;
    assert(ss_service_storage_memory(&volume, &op, out) == SS_STORAGE_INVALID);
    op.offset = UINT32_MAX;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_INVALID);
    op.offset = 0u;
    op.length = 33u;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_INVALID);
    op.length = 0u;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_INVALID);
    op.length = 1u;
    server.link.write = 0u;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_DENIED);
    assert(s_transfers == 2u);
    client.link.write = 0u;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_DENIED);
}

static void Storage_CheckTime(void)
{
    uint8_t bytes[1] = {0u};
    const SsStorageFile file = {.ram = bytes, .size = 1u};
    SsStorageVolume volume = {&file, 1u};
    SsStorageServer server = {.link = s_link};
    SsStorageClient client;
    SsStorageReply reply;
    SsStorageOp op = {.action = SS_STORAGE_WRITE, .length = 1u, .data = {42u}};
    s_transfers = 0u;
    s_now = 90u;
    assert(ss_service_storage_open(&client, s_link) == SS_STORAGE_OK);
    ++s_now;
    s_ports[0].full = 1u;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_FULL);
    assert(!client.active && client.ticket == 0u);
    s_ports[0].full = 0u;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    s_now += 10u;
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_TIMEOUT);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_TIMEOUT);
    assert(s_transfers == 0u);

    assert(ss_service_storage_open(&client, s_link) == SS_STORAGE_OK);
    ++s_now;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_OK);
    /* Reset before collecting ticket 1, then reuse 1 in another tick. */
    assert(ss_service_storage_open(&client, s_link) == SS_STORAGE_OK);
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_WAIT);
    ++s_now;
    op.data[0] = 43u;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_STALE);
    assert(client.active);
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_OK);
    s_now += 9u;
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_OK);
    assert(s_transfers == 2u && bytes[0] == 43u);

    s_ports[1].full = 1u;
    op.data[0] = 44u;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_FULL);
    s_now += 10u;
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_TIMEOUT);
    assert(!server.pending && s_transfers == 3u && bytes[0] == 44u);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_TIMEOUT);
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    /* A raw writer can supply malformed fields. Check on the owner's side. */
    SsStorageRequest bad;
    memcpy(&bad, s_ports[0].data, sizeof(bad));
    bad.op.length = 33u;
    memcpy(s_ports[0].data, &bad, sizeof(bad));
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_INVALID);
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    s_ports[0].info.tick_low = s_now - 1u;
    assert(ss_service_storage_serve_try(&server, Volume_Transfer, &volume) == SS_STORAGE_TIMEOUT);
    assert(s_transfers == 3u);
    s_now += 10u;
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_TIMEOUT);
    client.ticket = UINT32_MAX;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_STATE);
}

static void Diagnostics_CheckBackpressure(void)
{
    const SsDiagnosticLane log = {2u, SS_DIAGNOSTIC_LOG};
    const SsDiagnosticLane data = {3u, SS_DIAGNOSTIC_BINARY};
    const SsDiagnosticLane fault = {4u, SS_DIAGNOSTIC_FAULT};
    SsDiagnosticCounters stats = {0};
    const uint8_t payload[48] = {0u, 255u};
    SsDiagnosticRecord record;
    SsRecordInfo info;
    assert(ss_service_diagnostics_submit_try(log, &stats, 0u, payload, 49u) == SS_DIAGNOSTIC_INVALID);
    assert(ss_service_diagnostics_submit_try(log, &stats, 1u, "x", 1u) == SS_DIAGNOSTIC_OK);
    assert(ss_service_diagnostics_submit_try(log, &stats, 2u, "y", 1u) == SS_DIAGNOSTIC_FULL);
    assert(ss_service_diagnostics_submit_try(data, &stats, 3u, payload, 48u) == SS_DIAGNOSTIC_OK);
    assert(ss_service_diagnostics_submit_try(fault, &stats, 4u, NULL, 0u) == SS_DIAGNOSTIC_OK);
    assert(stats.dropped_full == 1u && stats.submitted == 3u && stats.rejected == 1u);
    assert(ss_service_diagnostics_take_try(data, &record, &info) == SS_DIAGNOSTIC_OK);
    assert(record.length == 48u && record.data[0] == 0u && record.data[1] == 255u);
    assert(ss_service_diagnostics_take_try(fault, &record, &info) == SS_DIAGNOSTIC_OK);
    assert(record.length == 0u && record.data[1] == 0u && record.code == 4u);
    stats.dropped_full = UINT32_MAX;
    assert(ss_service_diagnostics_submit_try(log, &stats, 5u, "z", 1u) == SS_DIAGNOSTIC_FULL);
    assert(stats.dropped_full == UINT32_MAX);
    assert(ss_service_diagnostics_take_try(log, &record, &info) == SS_DIAGNOSTIC_OK);
    assert(record.sequence == 1u && record.data[0] == 'x' && record.data[1] == 0u);
    assert(ss_service_diagnostics_take_try(log, &record, &info) == SS_DIAGNOSTIC_EMPTY);
    assert(ss_service_diagnostics_submit_try(log, &stats, 6u, payload, 1u) == SS_DIAGNOSTIC_OK);
    s_ports[2].data[0] = SS_DIAGNOSTIC_FAULT;
    assert(ss_service_diagnostics_take_try(log, &record, &info) == SS_DIAGNOSTIC_INVALID);
}

int main(void)
{
    Storage_CheckFiles();
    Storage_CheckTime();
    Diagnostics_CheckBackpressure();
    puts("PASS RAM/ROM, owner checks, queue saturation, timeout, wrap, late replies, diagnostics");
    return 0;
}
