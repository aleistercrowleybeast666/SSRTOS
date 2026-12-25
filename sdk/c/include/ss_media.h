#ifndef __SS_MEDIA_H
#define __SS_MEDIA_H
#include "ss_storage.h"

/* SD address is a sector number. NOR address is a byte offset, aligned to
 * 32 bytes for data or 4096 for erase. Only the named owner has authority.
 * Use a live stack block for PROGRAM start and READ poll, NULL otherwise. */
#define SS_MEDIA_READ UINT32_C(1)
#define SS_MEDIA_PROGRAM UINT32_C(2)
#define SS_MEDIA_ERASE UINT32_C(3)
#define SS_MEDIA_POLL UINT32_C(256)
#define SS_MEDIA_CANCEL UINT32_C(512)

typedef struct
{
    uint32_t first;
    uint32_t count;
} SsMediaExtent;

typedef struct
{
    const SsMediaExtent *files;
    uint32_t count;
} SsMediaVolume;

#ifdef __cplusplus
extern "C" {
#endif
SsResult ss_driver_media_try(SsId device, uint32_t code, uint32_t address, uint8_t *block);
/* Named QUADSPI owner. Address in bytes. Use 32 bytes on PROGRAM
 * start and READ poll. Supply NULL, 0 on every other phase. The NOR
 * wrapper rejects SD controllers before passing the buffer to the OS. */
SsResult ss_driver_nor_try(SsId device, uint32_t code, uint32_t address,
    uint8_t *buffer, uint32_t bytes);
/* Named card owner only. Use READ or PROGRAM with optional POLL or CANCEL.
 * Repeat first and blocks on each call. Pass a live stack array of blocks*512
 * bytes on PROGRAM start and READ poll, NULL on all other steps. */
SsResult ss_driver_card_try(SsId device, uint32_t code, uint32_t first,
    uint32_t blocks, uint8_t *buffer);
/* One static volume per owner. An extent is in 512-byte card sectors or
 * 4096-byte NOR sectors. This adapter performs no implicit erase. */
SsStorageResult ss_service_media_step(void *volume, SsStoragePhase phase,
    const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES]);
#ifdef __cplusplus
}
#endif

#endif
