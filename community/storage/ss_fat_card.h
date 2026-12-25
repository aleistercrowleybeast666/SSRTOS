#ifndef __SS_FAT_CARD_H
#define __SS_FAT_CARD_H

#include "ss_storage.h"

#ifdef __cplusplus
extern "C" {
#endif
/* One volume per isolated, periodic card worker. Logical LBA 0 is the start
 * of the configured grant. Mount never formats or repairs a failed volume. */
SsStorageResult ss_service_fat_card_mount(void);
SsStorageResult ss_service_fat_card_unmount(void);
SsStorageResult ss_service_fat_card_step(void *unused, SsStoragePhase phase,
    const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES]);
#ifdef __cplusplus
}
#endif

#endif
