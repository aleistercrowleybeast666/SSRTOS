#ifndef __SS_CORE_H
#define __SS_CORE_H

#include <stdint.h>
#include <stddef.h>

#define SS_CORE_ABI_VERSION UINT32_C(0x00010000)
#define SS_CORE_FOREVER UINT32_MAX
#define SS_CORE_MAX_INTERVAL INT32_MAX
#define SS_CORE_INVALID_ID UINT16_MAX

typedef uint16_t SsId;
typedef uint32_t SsTick;
typedef enum
{
    SS_OK = 0,
    SS_INVALID = -1,
    SS_FULL = -2,
    SS_EMPTY = -3,
    SS_TIMEOUT = -4,
    SS_DENIED = -5,
    SS_BUSY = -6,
    SS_STALE = -7,
    SS_STATE = -8,
    SS_OVERFLOW = -9,
    SS_CONTEXT = -10,
    SS_FAULT = -11,
    SS_UNSUPPORTED = -12,
    SS_EXHAUSTED = -13,
    SS_OWNER_DIED = -14,
    SS_PARTIAL = -15,
    SS_DEADLOCK = -16,
    SS_CANCELLED = -17,
    SS_WOULD_BLOCK = -18,
    SS_EXPIRED = -19,
    SS_IO = -20
} SsResult;

typedef struct
{
    SsId slot;
    SsId owner;
    uint32_t generation;
} SsHandle;

typedef struct
{
    uint32_t base;
    uint32_t size;
} SsRegion;

#ifdef __cplusplus
static_assert(sizeof(SsResult) == 4 && sizeof(SsHandle) == 8, "SSRTOS ABI");
#else
_Static_assert(sizeof(SsResult) == 4 && sizeof(SsHandle) == 8, "SSRTOS ABI");
#endif

#endif
