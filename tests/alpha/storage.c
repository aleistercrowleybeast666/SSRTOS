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
    uint32_t full;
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
    medium.begin = SS_STORAGE_WAIT;
    medium.abort = SS_STORAGE_IO;
    assert(ss_service_diagnostics_submit_try(log, &a, 4u, "log", 3u) == SS_DIAGNOSTIC_OK);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_WAIT);
    s_tick += 8u;
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_QUARANTINED);
    assert(ss_service_store_advance_try(Medium_Advance, &medium) == SS_STORAGE_QUARANTINED);
    assert(medium.aborts == 1u);
}

int main(void)
{
    Storage_CheckCancellation();
    Storage_CheckGeneration();
    Storage_CheckIsolation();
    Storage_CheckJournal();
    puts("PASS cancel race, rollover, generation fence, 10000 paired transfers, priority, partial, quarantine");
    return 0;
}
