#include "ss_storage.h"
#include "ss_app.h"
#include "ss_kernel.h"

_Static_assert(sizeof(SsStorageRequest) == 64u && sizeof(SsStorageReply) == 64u,
               "storage v1 wire size");

static SsStorageResult Storage_CheckLink(const SsStorageLink *link)
{
    if (link->request == link->response || link->request == SS_CORE_INVALID_ID ||
        link->response == SS_CORE_INVALID_ID || link->write > 1u ||
        link->timeout_ticks == 0u || link->timeout_ticks > SS_CORE_MAX_INTERVAL)
    {
        return SS_STORAGE_INVALID;
    }
    return SS_STORAGE_OK;
}

static SsStorageResult Storage_CheckOp(const SsStorageOp *op, uint32_t write)
{
    if (op == NULL || op->length == 0u || op->length > SS_STORAGE_BYTES ||
        op->offset > UINT32_MAX - op->length)
    {
        return SS_STORAGE_INVALID;
    }
    if (op->action == SS_STORAGE_READ) { return SS_STORAGE_OK; }
    if (op->action != SS_STORAGE_WRITE) { return SS_STORAGE_INVALID; }
    return write != 0u ? SS_STORAGE_OK : SS_STORAGE_DENIED;
}

static SsStorageResult Storage_PortResult(SsResult result)
{
    switch (result)
    {
        case SS_OK: return SS_STORAGE_OK;
        case SS_EMPTY: return SS_STORAGE_WAIT;
        case SS_FULL: return SS_STORAGE_FULL;
        case SS_EXPIRED:
        case SS_STALE: return SS_STORAGE_STALE;
        case SS_DENIED: return SS_STORAGE_DENIED;
        case SS_STATE: return SS_STORAGE_STATE;
        default: return SS_STORAGE_IO;
    }
}

static SsStorageResult Storage_ValidateResult(uint32_t code)
{
    switch (code)
    {
        case SS_STORAGE_OK:
        case SS_STORAGE_INVALID:
        case SS_STORAGE_DENIED:
        case SS_STORAGE_NOT_FOUND:
        case SS_STORAGE_BUSY:
        case SS_STORAGE_TIMEOUT:
        case SS_STORAGE_CANCELLED:
        case SS_STORAGE_OFFLINE:
        case SS_STORAGE_NO_SPACE:
        case SS_STORAGE_QUARANTINED:
        case SS_STORAGE_IO: return (SsStorageResult)code;
        default: return SS_STORAGE_IO;
    }
}

SsStorageResult ss_service_storage_open(SsStorageClient *client, SsStorageLink link)
{
    if (client == NULL || Storage_CheckLink(&link) != SS_STORAGE_OK)
    {
        return SS_STORAGE_INVALID;
    }
    *client = (SsStorageClient){.link = link, .issued = ss_kernel_time_now()};
    return SS_STORAGE_OK;
}

SsStorageResult ss_service_storage_submit_try(SsStorageClient *client, const SsStorageOp *op)
{
    if (client == NULL || Storage_CheckLink(&client->link) != SS_STORAGE_OK)
    {
        return SS_STORAGE_INVALID;
    }
    if (client->active != 0u) { return SS_STORAGE_BUSY; }
    const SsStorageResult valid = Storage_CheckOp(op, client->link.write);
    if (valid != SS_STORAGE_OK) { return valid; }
    const SsTick now = ss_kernel_time_now();
    if (client->ticket == 0u && client->issued == now) { return SS_STORAGE_WAIT; }
    if (client->ticket == UINT32_MAX) { return SS_STORAGE_STATE; }

    /* Construct on the caller's stack. Never leak unused bytes from the
     * application buffer or copy an uninitialized read destination. */
    SsStorageRequest wire = {
        .ticket = client->ticket + 1u,
        .issued = now,
        .timeout_ticks = client->link.timeout_ticks,
        .op = {.action = op->action, .file = op->file, .offset = op->offset, .length = op->length}
    };
    if (op->action == SS_STORAGE_WRITE)
    {
        for (uint32_t i = 0u; i < op->length; ++i) { wire.op.data[i] = op->data[i]; }
    }
    SsDelivery delivery;
    const SsResult result = ss_app_port_write_bytes(client->link.request, &wire, sizeof(wire), &delivery);
    if (result != SS_OK) { return Storage_PortResult(result); }
    client->active = 1u;
    client->ticket = wire.ticket;
    client->issued = now;
    client->file = op->file;
    client->offset = op->offset;
    client->length = op->length;
    return SS_STORAGE_OK;
}

static SsStorageResult Storage_CheckReply(const SsStorageClient *client,
                                          const SsStorageReply *wire, const SsRecordInfo *info)
{
    if (wire->ticket != client->ticket || wire->issued != client->issued ||
        wire->file != client->file || wire->offset != client->offset ||
        wire->accepted - wire->issued >= client->link.timeout_ticks ||
        info->tick_low - wire->issued >= client->link.timeout_ticks ||
        info->tick_low - wire->issued < wire->accepted - wire->issued ||
        info->schema_version != 1u)
    {
        return SS_STORAGE_STALE;
    }
    if (wire->length != (wire->status == SS_STORAGE_OK ? client->length : 0u))
    {
        return SS_STORAGE_IO;
    }
    return Storage_ValidateResult(wire->status);
}

SsStorageResult ss_service_storage_collect_try(SsStorageClient *client, SsStorageReply *reply)
{
    if (client == NULL || reply == NULL) { return SS_STORAGE_INVALID; }
    if (client->active == 0u) { return SS_STORAGE_STATE; }
    SsRecordInfo info;
    SsStorageReply wire;
    const SsResult result = ss_app_port_read_bytes_try(client->link.response, &wire, sizeof(wire), &info);
    if (ss_kernel_time_now() - client->issued >= client->link.timeout_ticks)
    {
        client->active = 0u;
        return SS_STORAGE_TIMEOUT;
    }
    SsStorageResult status = Storage_PortResult(result);
    if (status == SS_STORAGE_OK)
    {
        status = Storage_CheckReply(client, &wire, &info);
        if (status == SS_STORAGE_OK) { *reply = wire; }
    }
    if (status != SS_STORAGE_STALE && status != SS_STORAGE_WAIT) { client->active = 0u; }
    return status;
}

static SsStorageResult Storage_SendReply(SsStorageServer *server)
{
    if (ss_kernel_time_now() - server->reply.issued >= server->link.timeout_ticks)
    {
        server->pending = 0u;
        return SS_STORAGE_TIMEOUT;
    }
    SsDelivery delivery;
    const SsStorageReply wire = server->reply;
    const SsResult result = ss_app_port_write_bytes(server->link.response, &wire, sizeof(wire), &delivery);
    /* A full return queue retains only the completion. Never retry the I/O. */
    if (result != SS_FULL) { server->pending = 0u; }
    return Storage_PortResult(result);
}

static SsStorageResult Storage_Accept(const SsStorageServer *server,
                                      const SsStorageRequest *request, const SsRecordInfo *info)
{
    const SsTick limit = server->link.timeout_ticks;
    if (request->reserved != 0u || request->timeout_ticks != limit ||
        request->ticket == 0u || info->schema_version != 1u)
    {
        return SS_STORAGE_INVALID;
    }
    if (info->tick_low - request->issued >= limit ||
        ss_kernel_time_now() - request->issued >= limit)
    {
        return SS_STORAGE_TIMEOUT;
    }
    return SS_STORAGE_OK;
}

SsStorageResult ss_service_storage_serve_try(SsStorageServer *server, SsStorageTransfer transfer,
                                            void *context)
{
    if (server == NULL || transfer == NULL || Storage_CheckLink(&server->link) != SS_STORAGE_OK)
    {
        return SS_STORAGE_INVALID;
    }
    if (server->pending != 0u) { return Storage_SendReply(server); }

    SsRecordInfo info;
    SsStorageRequest request;
    const SsResult result = ss_app_port_read_bytes_try(server->link.request, &request, sizeof(request), &info);
    if (result != SS_OK) { return Storage_PortResult(result); }
    const SsStorageResult accepted = Storage_Accept(server, &request, &info);
    if (accepted != SS_STORAGE_OK) { return accepted; }

    const SsStorageOp *op = &request.op;
    SsStorageReply reply = {
        .ticket = request.ticket,
        .issued = request.issued,
        .accepted = info.tick_low,
        .file = op->file,
        .offset = op->offset,
        .generation = info.generation
    };
    SsStorageResult status = Storage_CheckOp(op, server->link.write);
    if (status == SS_STORAGE_OK)
    {
        uint8_t output[SS_STORAGE_BYTES] = {0};
        status = Storage_ValidateResult((uint32_t)transfer(context, op, output));
        if (status == SS_STORAGE_OK)
        {
            reply.length = op->length;
            if (op->action == SS_STORAGE_READ)
            {
                for (uint32_t i = 0u; i < op->length; ++i) { reply.data[i] = output[i]; }
            }
        }
    }
    reply.status = (uint32_t)status;
    server->reply = reply;
    server->pending = 1u;
    return Storage_SendReply(server);
}

SsStorageResult ss_service_storage_memory(void *context, const SsStorageOp *op,
                                         uint8_t output[SS_STORAGE_BYTES])
{
    const SsStorageVolume *volume = context;
    if (volume == NULL || volume->files == NULL || output == NULL ||
        Storage_CheckOp(op, 1u) != SS_STORAGE_OK)
    {
        return SS_STORAGE_INVALID;
    }
    if (op->file >= volume->count) { return SS_STORAGE_NOT_FOUND; }
    const SsStorageFile *file = &volume->files[op->file];
    if ((file->ram == NULL) == (file->rom == NULL) || op->offset + op->length > file->size)
    {
        return SS_STORAGE_INVALID;
    }
    if (op->action == SS_STORAGE_WRITE)
    {
        if (file->ram == NULL) { return SS_STORAGE_DENIED; }
        for (uint32_t i = 0u; i < op->length; ++i) { file->ram[op->offset + i] = op->data[i]; }
    }
    else
    {
        const uint8_t *data = file->ram != NULL ? file->ram : file->rom;
        for (uint32_t i = 0u; i < op->length; ++i) { output[i] = data[op->offset + i]; }
    }
    return SS_STORAGE_OK;
}

#define SS_STORAGE_CANCEL UINT32_C(3)

SsStorageResult ss_service_storage_cancel_try(SsStorageClient *client)
{
    if (client == NULL || Storage_CheckLink(&client->link) != SS_STORAGE_OK)
    {
        return SS_STORAGE_INVALID;
    }
    if (client->active != 1u) { return SS_STORAGE_STATE; }
    if (ss_kernel_time_now() - client->issued >= client->link.timeout_ticks)
    {
        client->active = 0u;
        return SS_STORAGE_TIMEOUT;
    }
    const SsStorageRequest wire = {
        .ticket = client->ticket, .issued = client->issued,
        .timeout_ticks = client->link.timeout_ticks, .op = {.action = SS_STORAGE_CANCEL}
    };
    SsDelivery delivery;
    const SsResult r = ss_app_port_write_bytes(client->link.request, &wire, sizeof(wire), &delivery);
    if (r == SS_OK) { client->active = 2u; }
    return Storage_PortResult(r);
}

static SsStorageResult Storage_Receive(SsStorageWorker *w)
{
    SsStorageRequest request;
    SsRecordInfo info = {0};
    if (w->deferred != 0u)
    {
        request = w->next;
        info.tick_low = w->next_tick;
        info.generation = w->next_generation;
        info.schema_version = 1u;
        w->deferred = 0u;
    }
    else
    {
        const SsResult r = ss_app_port_read_bytes_try(w->server.link.request, &request,
                                                     sizeof(request), &info);
        if (r != SS_OK) { return Storage_PortResult(r); }
    }
    const SsStorageResult accepted = Storage_Accept(&w->server, &request, &info);
    if (accepted != SS_STORAGE_OK) { return accepted; }
    /* A late cancel cannot consume or cancel a different request. */
    if (request.op.action == SS_STORAGE_CANCEL) { return SS_STORAGE_STALE; }
    w->server.reply = (SsStorageReply){
        .ticket = request.ticket, .issued = request.issued, .accepted = info.tick_low,
        .file = request.op.file, .offset = request.op.offset, .generation = info.generation
    };
    w->operation = request.op;
    return SS_STORAGE_OK;
}

/* Only one look-ahead slot. Stop polling the queue once it is occupied.
 * A new client generation implicitly withdraws the previous operation. */
static SsStorageResult Storage_CheckCancel(SsStorageWorker *w)
{
    if (w->deferred != 0u) { return SS_STORAGE_OK; }
    const SsStorageReply *active = &w->server.reply;
    SsStorageRequest wire;
    SsRecordInfo info;
    const SsResult r = ss_app_port_read_bytes_try(w->server.link.request, &wire, sizeof(wire), &info);
    if (r != SS_OK || Storage_Accept(&w->server, &wire, &info) != SS_STORAGE_OK)
    {
        return SS_STORAGE_OK;
    }
    if (wire.op.action == SS_STORAGE_CANCEL)
    {
        return wire.ticket == active->ticket && wire.issued == active->issued &&
               active->generation == info.generation ? SS_STORAGE_CANCELLED : SS_STORAGE_OK;
    }
    w->next = wire;
    w->next_tick = info.tick_low;
    w->next_generation = info.generation;
    w->deferred = 1u;
    return active->generation == info.generation ? SS_STORAGE_OK : SS_STORAGE_CANCELLED;
}

static SsStorageResult Storage_Finish(SsStorageWorker *w, SsStorageResult status,
                                      const uint8_t *output)
{
    if (status == SS_STORAGE_WAIT)
    {
        w->active = 1u;
        return status;
    }
    if (status == SS_STORAGE_QUARANTINED) { w->quarantined = 1u; }
    w->active = 0u;
    SsStorageReply *reply = &w->server.reply;
    reply->status = (uint32_t)Storage_ValidateResult((uint32_t)status);
    if (status == SS_STORAGE_OK)
    {
        reply->length = w->operation.length;
        if (w->operation.action == SS_STORAGE_READ)
        {
            for (uint32_t i = 0u; i < reply->length; ++i) { reply->data[i] = output[i]; }
        }
    }
    w->server.pending = 1u;
    return Storage_SendReply(&w->server);
}

SsStorageResult ss_service_storage_advance_try(SsStorageWorker *worker, SsStorageStep step,
                                               void *context)
{
    if (worker == NULL || step == NULL || Storage_CheckLink(&worker->server.link) != SS_STORAGE_OK)
    {
        return SS_STORAGE_INVALID;
    }
    if (worker->server.pending != 0u) { return Storage_SendReply(&worker->server); }
    uint8_t output[SS_STORAGE_BYTES] = {0};
    SsStorageResult status;
    if (worker->active == 0u)
    {
        status = Storage_Receive(worker);
        if (status != SS_STORAGE_OK) { return status; }
        status = Storage_CheckOp(&worker->operation, worker->server.link.write);
        if (worker->quarantined != 0u) { status = SS_STORAGE_QUARANTINED; }
        if (status == SS_STORAGE_OK)
        {
            status = step(context, SS_STORAGE_BEGIN, &worker->operation, output);
        }
    }
    else
    {
        status = Storage_CheckCancel(worker);
        if (ss_kernel_time_now() - worker->server.reply.issued >= worker->server.link.timeout_ticks)
        {
            status = SS_STORAGE_TIMEOUT;
        }
        if (status == SS_STORAGE_OK)
        {
            status = step(context, SS_STORAGE_POLL, &worker->operation, output);
        }
        else if (step(context, SS_STORAGE_ABORT, &worker->operation, output) != SS_STORAGE_OK)
        {
            status = SS_STORAGE_QUARANTINED;
        }
    }
    return Storage_Finish(worker, status, output);
}

SsStorageResult ss_service_storage_memory_step(void *context, SsStoragePhase phase,
    const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES])
{
    if (phase != SS_STORAGE_BEGIN) { return SS_STORAGE_STATE; }
    return ss_service_storage_memory(context, op, output);
}
