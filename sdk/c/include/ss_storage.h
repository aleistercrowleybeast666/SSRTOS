#ifndef __SS_STORAGE_H
#define __SS_STORAGE_H

#include "ss_core.h"

#define SS_STORAGE_BYTES 32u
#define SS_STORAGE_READ UINT32_C(1)
#define SS_STORAGE_WRITE UINT32_C(2)

typedef enum
{
    SS_STORAGE_OK = 0,
    SS_STORAGE_WAIT = 1,
    SS_STORAGE_FULL = 2,
    SS_STORAGE_BUSY = 3,
    SS_STORAGE_TIMEOUT = 4,
    SS_STORAGE_INVALID = 5,
    SS_STORAGE_DENIED = 6,
    SS_STORAGE_NOT_FOUND = 7,
    SS_STORAGE_IO = 8,
    SS_STORAGE_STATE = 9,
    SS_STORAGE_STALE = 10,
    SS_STORAGE_CANCELLED = 11,
    SS_STORAGE_OFFLINE = 12,
    SS_STORAGE_NO_SPACE = 13,
    SS_STORAGE_QUARANTINED = 14
} SsStorageResult;

/* Initialize from the participant's generated ss_services.h. Each side
 * uses its own local port numbers. The server decides write authority. */
typedef struct
{
    SsId request;
    SsId response;
    SsTick timeout_ticks;
    uint32_t write;
} SsStorageLink;

typedef struct
{
    uint32_t action;
    uint32_t file;
    uint32_t offset;
    uint32_t length;
    uint8_t data[SS_STORAGE_BYTES];
} SsStorageOp;

/* Version 1 records contain no pointers, paths or client-selected identity. */
typedef struct
{
    uint32_t ticket;
    SsTick issued;
    SsTick timeout_ticks;
    uint32_t reserved;
    SsStorageOp op;
} SsStorageRequest;

typedef struct
{
    uint32_t ticket;
    SsTick issued;
    uint32_t status;
    SsTick accepted;
    uint32_t file;
    uint32_t offset;
    uint32_t length;
    uint32_t generation;
    uint8_t data[SS_STORAGE_BYTES];
} SsStorageReply;

typedef struct
{
    SsStorageLink link;
    uint32_t ticket;
    SsTick issued;
    uint32_t file;
    uint32_t offset;
    uint32_t length;
    uint32_t active;
} SsStorageClient;

/* One zero-initialized state per server link, owned by a single thread.
 * Initialize link once. Do not switch links with an outstanding reply. */
typedef struct
{
    SsStorageLink link;
    uint32_t pending;
    SsStorageReply reply;
} SsStorageServer;

/* A callback runs in the storage owner's thread, never in a handler.
 * Complete one bounded chunk, or reject it. Do not retain pointers.
 * A successful read fills precisely op->length bytes of output. */
typedef SsStorageResult (*SsStorageTransfer)(void *context, const SsStorageOp *op,
                                            uint8_t output[SS_STORAGE_BYTES]);

typedef struct
{
    const uint8_t *rom;
    uint8_t *ram;
    uint32_t size;
} SsStorageFile;

typedef struct
{
    const SsStorageFile *files;
    uint32_t count;
} SsStorageVolume;

/* A step may return WAIT only after copying any needed inputs. No borrowed
 * pointer survives a call. Abort returns OK only after confirmed withdrawal.
 * Other abort results latch quarantine. A late cancellation can lose a race
 * with completion and never implies rollback of previously written bytes. */
typedef enum
{
    SS_STORAGE_BEGIN = 0,
    SS_STORAGE_POLL = 1,
    SS_STORAGE_ABORT = 2
} SsStoragePhase;

typedef SsStorageResult (*SsStorageStep)(void *context, SsStoragePhase phase,
    const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES]);

typedef struct
{
    SsStorageServer server;
    SsStorageOp operation;
    uint32_t active;
    uint32_t quarantined;
    uint32_t deferred;
    SsStorageRequest next;
    uint32_t next_tick;
    uint32_t next_generation;
} SsStorageWorker;

#ifdef __cplusplus
extern "C" {
#endif
/* Open at startup or after reset. The first submission waits for a new
 * tick, fencing pre-reset replies with the same sequence number. */
SsStorageResult ss_service_storage_open(SsStorageClient *client, SsStorageLink link);
SsStorageResult ss_service_storage_submit_try(SsStorageClient *client, const SsStorageOp *op);
SsStorageResult ss_service_storage_collect_try(SsStorageClient *client, SsStorageReply *reply);
/* The cancellation requires the stepped worker. Keep collecting until a
 * result or timeout. A timeout means outcome unknown, never retry blindly. */
SsStorageResult ss_service_storage_cancel_try(SsStorageClient *client);
SsStorageResult ss_service_storage_advance_try(SsStorageWorker *worker, SsStorageStep step,
                                               void *context);
SsStorageResult ss_service_storage_memory_step(void *context, SsStoragePhase phase,
    const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES]);
SsStorageResult ss_service_storage_serve_try(SsStorageServer *server, SsStorageTransfer transfer,
                                            void *context);
SsStorageResult ss_service_storage_memory(void *context, const SsStorageOp *op,
                                         uint8_t output[SS_STORAGE_BYTES]);
#ifdef __cplusplus
}
#endif

#endif
