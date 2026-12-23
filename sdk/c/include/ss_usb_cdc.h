#ifndef __SS_USB_CDC_H
#define __SS_USB_CDC_H

#include "ss_driver.h"

#define SS_CDC_READY UINT32_C(1)
#define SS_CDC_DTR UINT32_C(2)
#define SS_CDC_RECEIVED UINT32_C(4)
#define SS_CDC_TX_READY UINT32_C(8)

typedef enum
{
    SS_CDC_CONTINUE = 0,
    SS_CDC_SEND = 1,
    SS_CDC_STOP = 2
} SsCdcStepResult;

typedef struct
{
    uint32_t flags;
    uint32_t baud;
    SsDriverPacket rx;
    SsDriverPacket tx;
} SsCdcFrame;

/* The frame is valid only for this callback. SEND consumes tx exactly
 * when TX_READY is set. A zero-length packet is a valid transfer. */
typedef SsCdcStepResult (*SsCdcWork)(SsCdcFrame *frame, void *user);

#ifdef __cplusplus
static_assert(sizeof(SsCdcStepResult) == 4 && sizeof(SsCdcFrame) == 144, "SSRTOS CDC ABI");
extern "C" {
#else
_Static_assert(sizeof(SsCdcStepResult) == 4 && sizeof(SsCdcFrame) == 144, "SSRTOS CDC ABI");
#endif

/* Runs on the calling thread. Sleeps one tick between polls, returns
 * on STOP or error. The caller supplies its own authorized USB identity. */
SsResult ss_service_usb_cdc_run(SsId id, uint16_t vid, uint16_t pid, SsCdcWork work, void *user);

#ifdef __cplusplus
}
#endif
#endif
