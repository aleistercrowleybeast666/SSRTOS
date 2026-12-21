#ifndef __MEDIA_INTERNAL_H
#define __MEDIA_INTERNAL_H

#include "ss_media.h"

/* The client has no access to paths, device or mount identifiers. */
static inline SsStorageResult Media_Resolve(const SsMediaNamespace *space, const SsStorageOp *op,
                                            const uint8_t *output, char name[14])
{
    if (space == NULL || space->volume == NULL || op == NULL || output == NULL ||
        space->count == 0u || space->first >= 65536u || space->count > 65536u - space->first ||
        space->writable > 1u || space->limit == 0u || space->limit > INT32_MAX)
    {
        return SS_STORAGE_INVALID;
    }
    if (space->volume->faulted != 0u) { return SS_STORAGE_IO; }
    if (op->action != SS_STORAGE_READ && op->action != SS_STORAGE_WRITE) { return SS_STORAGE_INVALID; }
    if (op->action == SS_STORAGE_WRITE && !space->writable) { return SS_STORAGE_DENIED; }
    if (op->file >= space->count) { return SS_STORAGE_NOT_FOUND; }
    if (op->length == 0u || op->length > SS_STORAGE_BYTES ||
        op->offset > space->limit || op->length > space->limit - op->offset)
    {
        return SS_STORAGE_INVALID;
    }
    static const char pattern[] = "/SS000000.BIN";
    static const char digits[] = "0123456789ABCDEF";
    for (size_t i = 0u; i < sizeof(pattern); ++i) { name[i] = pattern[i]; }
    uint32_t id = space->first + op->file;
    for (uint32_t i = 0u; i < 4u; ++i)
    {
        name[8u - i] = digits[id & 15u];
        id >>= 4;
    }
    return SS_STORAGE_OK;
}

static inline SsStorageResult Media_Finish(SsMediaState *volume, SsStorageResult status)
{
    if (status == SS_STORAGE_IO || status == SS_STORAGE_TIMEOUT) { volume->faulted = 1u; }
    return status;
}

#endif
