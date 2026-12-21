#ifndef __SS_MEDIA_H
#define __SS_MEDIA_H

#include "ss_storage.h"

/* One volume state per physical medium, shared by ALL links to that medium.
 * One owner thread services those links sequentially. On a media fault the
 * owner must close/unmount and recover the medium before reinitializing. */
struct lfs;
typedef struct
{
    uint32_t faulted;
    struct lfs *littlefs;
    void *file_cache;
    uint32_t cache_bytes;
} SsMediaState;

/* Assigned by the owner, never by an incoming request. File i maps to
 * /SS00xxxx.BIN for xxxx = first + i. A single file has at most limit bytes. */
typedef struct
{
    SsMediaState *volume;
    uint32_t first;
    uint32_t count;
    uint32_t limit;
    uint32_t writable;
} SsMediaNamespace;

#ifdef __cplusplus
extern "C" {
#endif

/* Context is an SsMediaNamespace*. Use only with a mounted drive 0. */
SsStorageResult ss_service_storage_fatfs(void *context, const SsStorageOp *op,
                                        uint8_t output[SS_STORAGE_BYTES]);

/* Use a mounted littlefs volume and a dedicated cache of at least cache_size. */
SsStorageResult ss_service_storage_littlefs(void *context, const SsStorageOp *op,
                                           uint8_t output[SS_STORAGE_BYTES]);

#ifdef __cplusplus
}
#endif

#endif
