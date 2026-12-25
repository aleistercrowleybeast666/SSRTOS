/* Host-only one-slot fabric, deterministic time and two independent backends. */
#include "ss_services.h"
#include "ss_kernel.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef struct
{
    uint8_t data[64];
    SsRecordInfo info;
    uint32_t full, expired;
} StorageSlot;

typedef struct
{
    uint32_t begins, polls, aborts;
    SsStorageResult begin, result, abort;
} StorageBackend;

static StorageSlot s_ports[6];
static SsTick s_tick = UINT32_MAX - 4u;
static uint32_t s_generation = 1u;

SsTick ss_kernel_time_now(void) { return s_tick; }

SsResult ss_app_port_write_bytes(SsId port, const void *data, uint32_t bytes, SsDelivery *report)
{
    assert(port < 6u && bytes == 64u);
    StorageSlot *slot = &s_ports[port];
    if (slot->full != 0u) { return SS_FULL; }
    memcpy(slot->data, data, bytes);
    slot->info.tick_low = s_tick;
    slot->info.generation = s_generation;
    slot->info.schema_version = 1u;
    ++slot->info.sequence;
    slot->full = 1u;
    *report = (SsDelivery){.delivered = 1u};
    return SS_OK;
}

SsResult ss_app_port_read_bytes_try(SsId port, void *data, uint32_t bytes, SsRecordInfo *info)
{
    assert(port < 6u && bytes == 64u);
    StorageSlot *slot = &s_ports[port];
    if (slot->expired != 0u) { slot->expired = 0u; return SS_EXPIRED; }
    if (slot->full == 0u) { return SS_EMPTY; }
    memcpy(data, slot->data, bytes);
    *info = slot->info;
    slot->full = 0u;
    return SS_OK;
}

static SsStorageResult Medium_Advance(void *context, SsStoragePhase phase,
                                      const SsStorageOp *op, uint8_t *out)
{
    StorageBackend *b = context;
    assert(op != NULL && out != NULL && op->length <= 32u);
    out[0] = 0xacu;
    if (phase == SS_STORAGE_ABORT) { ++b->aborts; return b->abort; }
    if (phase == SS_STORAGE_POLL) { ++b->polls; return b->result; }
    ++b->begins;
    return b->begin;
}

static const SsStorageLink s_link = {0u, 1u, 8u, 1u};
static const SsStorageOp s_read = {.action = SS_STORAGE_READ, .length = 1u};

static void Storage_CheckCancellation(void)
{
    SsStorageClient client;
    SsStorageReply reply;
    SsStorageWorker worker = {.server = {.link = s_link}};
    StorageBackend a = {.begin = SS_STORAGE_WAIT};
    assert(ss_service_storage_open(&client, s_link) == SS_STORAGE_OK);
    ++s_tick;
    assert(ss_service_storage_submit_try(&client, &s_read) == SS_STORAGE_OK);
    assert(ss_service_storage_cancel_try(&client) == SS_STORAGE_FULL && client.active == 1u);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &a) == SS_STORAGE_WAIT);
    assert(ss_service_storage_cancel_try(&client) == SS_STORAGE_OK);
    assert(ss_service_storage_cancel_try(&client) == SS_STORAGE_STATE);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &a) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_CANCELLED);
    assert(a.aborts == 1u && a.polls == 0u && worker.quarantined == 0u);

    /* Cancellation after completion must not replace the committed reply. */
    a.begin = SS_STORAGE_OK;
    assert(ss_service_storage_submit_try(&client, &s_read) == SS_STORAGE_OK);
    s_ports[1].full = 1u;
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &a) == SS_STORAGE_FULL);
    assert(ss_service_storage_cancel_try(&client) == SS_STORAGE_OK);
    s_ports[1].full = 0u;
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &a) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_OK && reply.data[0] == 0xacu);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &a) == SS_STORAGE_STALE);
    assert(a.begins == 2u && a.aborts == 1u);
    /* A timeout crossing UINT32_MAX requests one abort. Unknown state stays isolated. */
    a.begin = SS_STORAGE_WAIT;
    a.abort = SS_STORAGE_IO;
    assert(ss_service_storage_submit_try(&client, &s_read) == SS_STORAGE_OK);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &a) == SS_STORAGE_WAIT);
    s_tick += 8u;
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &a) == SS_STORAGE_TIMEOUT);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_TIMEOUT);
    assert(worker.quarantined == 1u && a.aborts == 2u);
    assert(ss_service_storage_submit_try(&client, &s_read) == SS_STORAGE_OK);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &a) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_QUARANTINED);
    assert(a.begins == 3u && a.aborts == 2u);
}

static void Storage_CheckGeneration(void)
{
    SsStorageWorker worker = {.server = {.link = s_link}};
    StorageBackend medium = {.begin = SS_STORAGE_WAIT};
    SsStorageClient old, next;
    SsStorageReply reply;
    assert(ss_service_storage_open(&old, s_link) == SS_STORAGE_OK);
    ++s_tick;
    assert(ss_service_storage_submit_try(&old, &s_read) == SS_STORAGE_OK);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_WAIT);
    ++s_generation;
    assert(ss_service_storage_open(&next, s_link) == SS_STORAGE_OK);
    ++s_tick;
    assert(ss_service_storage_submit_try(&next, &s_read) == SS_STORAGE_OK);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_OK);
    assert(medium.aborts == 1u && worker.deferred == 1u);
    assert(ss_service_storage_collect_try(&next, &reply) == SS_STORAGE_STALE);
    medium.begin = SS_STORAGE_OK;
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&next, &reply) == SS_STORAGE_OK);
    assert(reply.generation == s_generation && reply.issued == next.issued);
    next.ticket = UINT32_MAX;
    assert(ss_service_storage_submit_try(&next, &s_read) == SS_STORAGE_STATE);
}

static void Storage_CheckIsolation(void)
{
    const SsStorageLink b = {2u, 3u, 8u, 1u};
    SsStorageClient ca, cb;
    SsStorageReply reply;
    SsStorageWorker wa = {.server = {.link = s_link}}, wb = {.server = {.link = b}};
    StorageBackend dead = {0}, good = {0};
    assert(ss_service_storage_open(&ca, s_link) == SS_STORAGE_OK);
    assert(ss_service_storage_open(&cb, b) == SS_STORAGE_OK);
    for (uint32_t round = 0u; round < 10000u; ++round)
    {
        s_tick += 1u;
        dead.begin = (round & 1u) == 0u ? SS_STORAGE_OFFLINE : SS_STORAGE_NO_SPACE;
        assert(ss_service_storage_submit_try(&ca, &s_read) == SS_STORAGE_OK);
        assert(ss_service_storage_submit_try(&cb, &s_read) == SS_STORAGE_OK);
        assert(ss_service_storage_advance_try(&wa, Medium_Advance, &dead) == SS_STORAGE_OK);
        assert(ss_service_storage_advance_try(&wb, Medium_Advance, &good) == SS_STORAGE_OK);
        assert(ss_service_storage_collect_try(&ca, &reply) == dead.begin);
        assert(ss_service_storage_collect_try(&cb, &reply) == SS_STORAGE_OK);
        assert(reply.data[0] == 0xacu && reply.ticket == round + 1u);
    }
    assert(dead.begins == 10000u && good.begins == 10000u);
}

static void Storage_CheckArguments(void)
{
    SsStorageClient client = {0};
    SsStorageWorker worker = {0};
    StorageBackend medium = {0};
    assert(ss_service_storage_cancel_try(NULL) == SS_STORAGE_INVALID);
    assert(ss_service_storage_cancel_try(&client) == SS_STORAGE_INVALID);
    assert(ss_service_storage_advance_try(NULL, Medium_Advance, &medium) == SS_STORAGE_INVALID);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_INVALID);
    worker.server.link = s_link;
    assert(ss_service_storage_advance_try(&worker, NULL, &medium) == SS_STORAGE_INVALID);
    assert(ss_service_storage_open(&client, s_link) == SS_STORAGE_OK);
    ++s_tick;
    assert(ss_service_storage_submit_try(&client, &s_read) == SS_STORAGE_OK);
    s_tick += s_link.timeout_ticks;
    assert(ss_service_storage_cancel_try(&client) == SS_STORAGE_TIMEOUT);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_TIMEOUT);
    assert(!client.active && !medium.begins);
    SsStorageReply reply;
    const SsStorageOp write = {.action = SS_STORAGE_WRITE, .length = 2u, .data = {66u, 3u}};
    uint8_t ram[4] = {0};
    const SsStorageFile file = {.ram = ram, .size = sizeof ram};
    SsStorageVolume volume = {.files = &file, .count = 1u};
    assert(ss_service_storage_submit_try(&client, &write) == SS_STORAGE_OK);
    assert(ss_service_storage_advance_try(&worker, ss_service_storage_memory_step, &volume) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_OK);
    assert(ram[0] == 66u && ram[1] == 3u && ram[2] == 0u);
    assert(ss_service_storage_memory_step(&volume, SS_STORAGE_ABORT, &write, reply.data) == SS_STORAGE_STATE);
}

/* Mutate exactly one independent cancellation key. A different ticket, time,
 * generation, or schema must not abort the current physical operation. */
static void Storage_CheckCancelIdentity(void)
{
    for (uint32_t i = 0u; i < 4u; ++i)
    {
        SsStorageClient client;
        SsStorageWorker worker = {.server = {.link = s_link}};
        StorageBackend medium = {.begin = SS_STORAGE_WAIT};
        SsStorageReply reply;
        assert(ss_service_storage_open(&client, s_link) == SS_STORAGE_OK);
        ++s_tick;
        assert(ss_service_storage_submit_try(&client, &s_read) == SS_STORAGE_OK);
        assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_WAIT);
        assert(ss_service_storage_cancel_try(&client) == SS_STORAGE_OK);
        SsStorageRequest wire;
        memcpy(&wire, s_ports[0].data, sizeof(wire));
        if (i == 0u) { ++wire.ticket; }
        if (i == 1u) { --wire.issued; }
        if (i == 2u) { ++s_ports[0].info.generation; }
        if (i == 3u) { ++s_ports[0].info.schema_version; }
        memcpy(s_ports[0].data, &wire, sizeof(wire));
        assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_OK);
        assert(medium.aborts == 0u && medium.polls == 1u);
        assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_OK);
        assert(reply.data[0] == 0xacu);
    }
    /* The look-ahead request stays bounded while the original job runs. */
    SsStorageClient first, second;
    SsStorageWorker worker = {.server = {.link = s_link}};
    StorageBackend medium = {.begin = SS_STORAGE_WAIT, .result = SS_STORAGE_WAIT};
    SsStorageReply reply;
    assert(ss_service_storage_open(&first, s_link) == SS_STORAGE_OK);
    assert(ss_service_storage_open(&second, s_link) == SS_STORAGE_OK);
    ++s_tick;
    assert(ss_service_storage_submit_try(&first, &s_read) == SS_STORAGE_OK);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_WAIT);
    ++s_tick;
    assert(ss_service_storage_submit_try(&second, &s_read) == SS_STORAGE_OK);
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_WAIT);
    assert(worker.deferred == 1u);
    medium.result = SS_STORAGE_OK;
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&first, &reply) == SS_STORAGE_OK);
    medium.begin = SS_STORAGE_OK;
    assert(ss_service_storage_advance_try(&worker, Medium_Advance, &medium) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&second, &reply) == SS_STORAGE_OK);
    assert(!worker.deferred && !worker.active && medium.begins == 2u);
}

static SsStorageResult Medium_Reenter(void *context, SsStoragePhase phase,
                                      const SsStorageOp *op, uint8_t *out)
{
    assert(ss_service_store_advance_try(Medium_Advance, context) == SS_STORAGE_BUSY);
    return Medium_Advance(context, phase, op, out);
}

static void Storage_CheckRoutes(void)
{
    SsStoreStats stats;
    SsStorageReply reply;
    StorageBackend medium = {.begin = SS_STORAGE_WAIT};
    SsStorageClient client;
    const SsStorageOp op = {.file = 2u, .length = 1u, .action = SS_STORAGE_READ};
    assert(ss_service_store_stats(7u, &stats) == SS_STORAGE_NOT_FOUND);
    assert(ss_service_store_stats(1u, NULL) == SS_STORAGE_INVALID);
    assert(ss_service_store_advance_try(NULL, &medium) == SS_STORAGE_INVALID);
    assert(ss_service_storage_open(&client, s_link) == SS_STORAGE_OK);
    ++s_tick;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    assert(ss_service_store_advance_try(Medium_Reenter, &medium) == SS_STORAGE_WAIT);
    assert(ss_service_store_advance_try(Medium_Reenter, &medium) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_OK);
    assert(reply.data[0] == 0xacu);
}

static void Storage_CheckJournal(void)
{
    const SsDiagnosticLane fault = {4u, SS_DIAGNOSTIC_FAULT}, log = {5u, SS_DIAGNOSTIC_LOG};
    SsDiagnosticCounters a = {0}, b = {0};
    StorageBackend medium = {0};
    SsStoreStats f, l;
    assert((uintptr_t)ss_service_store_buffer() % 32u == 0u);
    assert(ss_service_diagnostics_submit_try(log, &a, 4u, "log", 3u) == SS_DIAGNOSTIC_OK);
    assert(ss_service_diagnostics_submit_try(log, &a, 4u, "log", 3u) == SS_DIAGNOSTIC_FULL);
    assert(ss_service_diagnostics_submit_try(fault, &b, 5u, "fault", 5u) == SS_DIAGNOSTIC_OK);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    assert(s_ports[4].full == 0u && s_ports[5].full == 1u);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_OK);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    assert(s_ports[5].full == 1u); /* one client dispatch between channels */
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    assert(s_ports[5].full == 0u);
    medium.begin = SS_STORAGE_NO_SPACE;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_NO_SPACE);
    assert(ss_service_store_stats(1u, &f) == SS_STORAGE_OK && f.written == 1u && !f.errors);
    assert(ss_service_store_stats(0u, &l) == SS_STORAGE_OK && l.partial == 1u && !l.written);
    assert(a.dropped_full == 1u && l.next_slot == 0u && l.errors == 1u);
    /* Recording files are never addressable through the client port. */
    SsStorageClient client;
    SsStorageReply reply;
    assert(ss_service_storage_open(&client, s_link) == SS_STORAGE_OK);
    ++s_tick;
    assert(ss_service_storage_submit_try(&client, &s_read) == SS_STORAGE_OK);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_DENIED);
    assert(medium.begins == 4u);
    /* Cold and in-flight expirations have different withdrawal duties. */
    medium.begin = SS_STORAGE_OK;
    assert(ss_service_diagnostics_submit_try(log, &a, 4u, "A", 1u) == SS_DIAGNOSTIC_OK);
    s_ports[5].info.schema_version = 2u;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    assert(ss_service_store_stats(0u, &l) == SS_STORAGE_OK && l.invalid == 1u);

    assert(ss_service_diagnostics_submit_try(log, &a, 4u, "B", 1u) == SS_DIAGNOSTIC_OK);
    s_tick += 8u;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_TIMEOUT);
    assert(ss_service_store_stats(0u, &l) == SS_STORAGE_OK && l.expired == 1u && l.gaps == 1u);
    assert(medium.aborts == 0u);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);

    medium.begin = SS_STORAGE_WAIT;
    assert(ss_service_diagnostics_submit_try(log, &a, 4u, "C", 1u) == SS_DIAGNOSTIC_OK);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    s_tick += 8u;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_TIMEOUT);
    assert(medium.aborts == 1u);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);

    /* Sequence rollover must not create a spurious multi-billion-record gap. */
    assert(ss_service_diagnostics_submit_try(log, &a, 4u, "D", 1u) == SS_DIAGNOSTIC_OK);
    s_ports[5].info.sequence = 1u;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    medium.begin = SS_STORAGE_OK;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_OK);
    assert(ss_service_store_stats(0u, &l) == SS_STORAGE_OK && l.gaps == 1u && l.sequence == 1u);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    medium.begin = SS_STORAGE_WAIT;
    medium.abort = SS_STORAGE_IO;
    assert(ss_service_diagnostics_submit_try(log, &a, 4u, "log", 3u) == SS_DIAGNOSTIC_OK);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    s_tick += 8u;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_QUARANTINED);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_QUARANTINED);
    assert(medium.aborts == 2u);
}

static void Storage_CheckCounters(void)
{
    StorageBackend medium = {0};
    SsDiagnosticCounters counters = {0};
    const SsDiagnosticLane log = {5u, SS_DIAGNOSTIC_LOG};
    SsStoreStats stats;
    s_ports[5].expired = 1u;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    assert(ss_service_store_stats(0u, &stats) == SS_STORAGE_OK && stats.expired == 1u);
    const uint32_t ids[] = {1u, UINT32_MAX, 1u, UINT32_MAX};
    for (uint32_t i = 0u; i < 4u; ++i)
    {
        assert(ss_service_diagnostics_submit_try(log, &counters, 2u, "x", 1u) == SS_DIAGNOSTIC_OK);
        s_ports[5].info.sequence = ids[i];
        for (uint32_t k = 0u; k < 3u; ++k)
        {
            if (ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_OK) { break; }
        }
        assert(ss_service_store_stats(0u, &stats) == SS_STORAGE_OK && stats.written == i + 1u);
    }
    assert(stats.gaps == UINT32_MAX);
}

static void Storage_CheckClients(void)
{
    const SsStorageLink other = {2u, 3u, 8u, 1u};
    const SsStorageOp op = {.file = 9u, .length = 1u, .action = SS_STORAGE_READ};
    SsStorageClient first, second;
    SsStorageReply reply;
    StorageBackend medium = {.begin = SS_STORAGE_WAIT};
    assert(ss_service_storage_open(&first, s_link) == SS_STORAGE_OK);
    assert(ss_service_storage_open(&second, other) == SS_STORAGE_OK);
    ++s_tick;
    assert(ss_service_storage_submit_try(&first, &op) == SS_STORAGE_OK);
    assert(ss_service_storage_submit_try(&second, &op) == SS_STORAGE_OK);
    /* Both clients ready. First keeps the device during WAIT. Its full
     * return queue must then yield the device without repeating the read. */
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    assert(!s_ports[0].full && s_ports[2].full && medium.begins == 1u);
    s_ports[1].full = 1u;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_FULL);
    medium.begin = SS_STORAGE_OK;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&second, &reply) == SS_STORAGE_OK);
    s_ports[1].full = 0u;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&first, &reply) == SS_STORAGE_OK);
    assert(medium.begins == 2u && medium.polls == 1u);
    ++s_tick;
    assert(ss_service_storage_submit_try(&second, &op) == SS_STORAGE_OK);
    medium.begin = SS_STORAGE_QUARANTINED;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_OK);
    assert(ss_service_storage_collect_try(&second, &reply) == SS_STORAGE_QUARANTINED);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_QUARANTINED);
    assert(medium.begins == 3u);
}

int main(int argc, char **argv)
{
    if (argc == 2)
    {
        if (strcmp(argv[1], "clients") == 0) { Storage_CheckClients(); }
        else if (strcmp(argv[1], "counters") == 0) { Storage_CheckCounters(); }
        else { return 2; }
        printf("PASS storage %s\n", argv[1]);
        return 0;
    }
    assert(argc == 1);
    Storage_CheckCancellation();
    Storage_CheckGeneration();
    Storage_CheckIsolation();
    Storage_CheckArguments();
    Storage_CheckCancelIdentity();
    Storage_CheckRoutes();
    Storage_CheckJournal();
    puts("PASS cancel race, rollover, generation fence, 10000 paired transfers, priority, partial, quarantine");
    return 0;
}
