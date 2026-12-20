#ifndef __TMP102_H
#define __TMP102_H

#include "ss_core.h"

typedef enum
{
    TMP102_IDLE,
    TMP102_READY,
    TMP102_PENDING,
    TMP102_INVALID,
    TMP102_TRANSPORT_ERROR,
    TMP102_BAD_FRAME
} Tmp102ReadResult;

/* Initialize with {.bus = SS_DEVICE_I2C1}. Keep the object private to one
 * thread and leave the bus and generation unchanged while polling. */
typedef struct
{
    SsId bus;
    uint32_t generation;
    SsResult transport;
} Tmp102Reader;

#ifdef __cplusplus
extern "C" {
#endif

SsResult Tmp102_WaitFirstSample(void);
Tmp102ReadResult Tmp102_TryRead(Tmp102Reader *reader, int16_t *sixteenths);
SsResult Tmp102_Cancel(Tmp102Reader *reader);

#ifdef __cplusplus
}
#endif

#endif
