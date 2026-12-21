#ifndef __MEDIA_MODEL_H
#define __MEDIA_MODEL_H

#include "ss_media.h"

/* In-memory test fixtures only. No physical driver or peripheral. */
typedef struct
{
    uint32_t reads, writes, erases, syncs;
} MediaTraffic;

SsStorageResult Model_Mount(SsMediaState *medium, uint32_t fresh);
SsStorageResult Model_Unmount(void);
void Model_FailSync(uint32_t active);
MediaTraffic Model_GetTraffic(void);

#endif
