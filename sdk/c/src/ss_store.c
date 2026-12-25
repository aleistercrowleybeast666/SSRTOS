#include "ss_services.h"
#include "ss_store.h"
#include "ss_kernel.h"

_Alignas(32) static uint8_t s_buffer[SS_STORAGE_BUFFER_BYTES];
static uint32_t s_quarantined;

uint8_t *ss_service_store_buffer(void)
{
    return s_buffer;
}

#if SS_STORAGE_ROUTE_COUNT > 0
static const SsStoreRoute s_routes[] = SS_STORAGE_ROUTES_INIT;
static SsStoreStats s_stats[SS_STORAGE_ROUTE_COUNT];
static struct
{
    SsDiagnosticRecord record;
    SsTick issued;
    uint32_t index;
    uint32_t half;
    uint32_t polling;
    uint32_t active;
} s_record;

static void Store_Add(uint32_t *value, uint32_t count)
{
    *value = count > UINT32_MAX - *value ? UINT32_MAX : *value + count;
}

static SsStorageResult Store_SelectRecord(void)
{
    for (uint32_t i = 0u; i < SS_STORAGE_ROUTE_COUNT; ++i)
    {
        SsRecordInfo info;
        SsStoreStats *stats = &s_stats[i];
        const SsDiagnosticResult result = ss_service_diagnostics_take_try(
            s_routes[i].lane, &s_record.record, &info);
        if (result == SS_DIAGNOSTIC_EMPTY) { continue; }
        if (result == SS_DIAGNOSTIC_EXPIRED)
        {
            Store_Add(&stats->expired, 1u);
            continue;
        }
        if (result != SS_DIAGNOSTIC_OK)
        {
            Store_Add(&stats->invalid, 1u);
            continue;
        }
        if (info.generation == stats->generation && info.sequence > stats->sequence)
        {
            Store_Add(&stats->gaps, info.sequence - stats->sequence - 1u);
        }
        stats->generation = info.generation;
        stats->sequence = info.sequence;
        s_record.issued = info.tick_low;
        s_record.index = i;
        s_record.half = 0u;
        s_record.polling = 0u;
        s_record.active = 1u;
        return SS_STORAGE_OK;
    }
    return SS_STORAGE_WAIT;
}

static SsStorageResult Store_RecordStep(SsStorageStep step, void *context)
{
    const SsStoreRoute *r = &s_routes[s_record.index];
    SsStoreStats *stats = &s_stats[s_record.index];
    SsStorageOp op = {.action = SS_STORAGE_WRITE, .file = r->file,
        .offset = stats->next_slot * 64u + s_record.half * 32u, .length = SS_STORAGE_BYTES};
    const uint8_t *data = (const uint8_t *)&s_record.record;
    for (uint32_t i = 0u; i < SS_STORAGE_BYTES; ++i)
    {
        op.data[i] = data[32u * s_record.half + i];
    }
    uint8_t output[SS_STORAGE_BYTES] = {0};
    SsStorageResult result;
    if (ss_kernel_time_now() - s_record.issued >= SS_STORAGE_TIMEOUT_TICKS)
    {
        Store_Add(&stats->expired, 1u);
        result = SS_STORAGE_TIMEOUT;
        if (s_record.polling != 0u && step(context, SS_STORAGE_ABORT, &op, output) != SS_STORAGE_OK)
        {
            result = SS_STORAGE_QUARANTINED;
        }
    }
    else
    {
        result = step(context, s_record.polling != 0u ? SS_STORAGE_POLL : SS_STORAGE_BEGIN,
                      &op, output);
    }
    if (result == SS_STORAGE_WAIT)
    {
        s_record.polling = 1u;
        return result;
    }
    s_record.polling = 0u;
    if (result == SS_STORAGE_OK && s_record.half == 0u)
    {
        s_record.half = 1u;
        return SS_STORAGE_WAIT;
    }
    if (result == SS_STORAGE_OK)
    {
        Store_Add(&stats->written, 1u);
    }
    else
    {
        Store_Add(&stats->errors, 1u);
        if (s_record.half != 0u) { Store_Add(&stats->partial, 1u); }
        if (result == SS_STORAGE_QUARANTINED) { s_quarantined = 1u; }
    }
    /* Never silently retry a partially completed record. */
    if (++stats->next_slot == r->slots) { stats->next_slot = 0u; }
    s_record.active = 0u;
    return result;
}
#endif

SsStorageResult ss_service_store_stats(uint32_t file, SsStoreStats *stats)
{
    if (stats == NULL) { return SS_STORAGE_INVALID; }
#if SS_STORAGE_ROUTE_COUNT > 0
    for (uint32_t i = 0u; i < SS_STORAGE_ROUTE_COUNT; ++i)
    {
        if (s_routes[i].file == file)
        {
            *stats = s_stats[i];
            return SS_STORAGE_OK;
        }
    }
#else
    (void)file;
#endif
    return SS_STORAGE_NOT_FOUND;
}

#if SS_STORAGE_CLIENT_COUNT > 0
static SsStorageWorker s_workers[] = SS_STORAGE_WORKERS_INIT;
static uint32_t s_next;
typedef struct
{
    SsStorageStep step;
    void *context;
} SsStoreCall;

static SsStorageResult Store_RequestStep(void *opaque, SsStoragePhase phase,
                                         const SsStorageOp *op, uint8_t *output)
{
    const SsStoreCall *call = opaque;
#if SS_STORAGE_ROUTE_COUNT > 0
    for (uint32_t i = 0u; i < SS_STORAGE_ROUTE_COUNT; ++i)
    {
        if (s_routes[i].file == op->file) { return SS_STORAGE_DENIED; }
    }
#endif
    return call->step(call->context, phase, op, output);
}

static SsStorageResult Store_ClientStep(SsStorageStep step, void *context)
{
    SsStorageWorker *w = &s_workers[s_next];
    SsStoreCall call = {.step = step, .context = context};
    const SsStorageResult result = ss_service_storage_advance_try(w, Store_RequestStep, &call);
    if (w->quarantined != 0u) { s_quarantined = 1u; }
    if (w->active == 0u && ++s_next == SS_STORAGE_CLIENT_COUNT) { s_next = 0u; }
    return result;
}
#endif

static SsStorageResult Store_Dispatch(SsStorageStep step, void *context)
{
    if (step == NULL) { return SS_STORAGE_INVALID; }
    if (s_quarantined != 0u) { return SS_STORAGE_QUARANTINED; }
#if SS_STORAGE_ROUTE_COUNT > 0
    if (s_record.active != 0u) { return Store_RecordStep(step, context); }
#if SS_STORAGE_CLIENT_COUNT > 0
    /* Alternate admissions, never switch during a transfer. A stalled reply
     * only occupies its own slot, not the physical transaction. */
    static uint32_t client_turn;
    if (s_workers[s_next].active != 0u || client_turn != 0u)
    {
        client_turn = 0u;
        return Store_ClientStep(step, context);
    }
    client_turn = 1u;
#endif
    if (Store_SelectRecord() == SS_STORAGE_OK) { return Store_RecordStep(step, context); }
#endif
#if SS_STORAGE_CLIENT_COUNT > 0
    return Store_ClientStep(step, context);
#else
    return SS_STORAGE_WAIT;
#endif
}

SsStorageResult ss_service_store_advance_try(SsStorageStep step, void *context)
{
    static uint32_t stepping;
    if (stepping != 0u) { return SS_STORAGE_BUSY; }
    stepping = 1u;
    const SsStorageResult result = Store_Dispatch(step, context);
    stepping = 0u;
    return result;
}
