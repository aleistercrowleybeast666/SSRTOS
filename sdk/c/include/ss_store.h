#ifndef __SS_STORE_H
#define __SS_STORE_H

#include "ss_storage.h"
#include "ss_diagnostics.h"

typedef struct
{
    SsDiagnosticLane lane;
    uint32_t file;
    uint32_t slots;
    uint32_t priority;
} SsStoreRoute;

typedef struct
{
    uint32_t written;
    uint32_t expired;
    uint32_t invalid;
    uint32_t gaps;
    uint32_t errors;
    uint32_t partial;
    uint32_t sequence;
    uint32_t generation;
    uint32_t next_slot;
} SsStoreStats;

#ifdef __cplusplus
extern "C" {
#endif
/* Only the owning partition contains these functions and static storage.
 * One worker, one backend context for its lifetime. Each advance performs
 * at most one media step. Only a confirmed idle device can change hands. */
uint8_t *ss_service_store_buffer(void);
SsStorageResult ss_service_store_advance_try(SsStorageStep step, void *context);
SsStorageResult ss_service_store_stats(uint32_t file, SsStoreStats *stats);
#ifdef __cplusplus
}
#endif
#endif
