#include "ss_usb_cdc.h"
#include "ss_config.h"

/* Supply a VID and PID you are authorized to use. These invalid defaults
 * keep the example disconnected until the application is configured. */
#define CDC_VID 0u
#define CDC_PID 0u

static SsCdcStepResult Echo_TryReply(SsCdcFrame *frame, void *user)
{
    (void)user;
    if ((frame->flags & SS_CDC_RECEIVED) != 0u)
    {
        frame->tx = frame->rx;
        return SS_CDC_SEND;
    }
    return SS_CDC_CONTINUE;
}

void Client_Run(void)
{
    SsResult result = ss_service_usb_cdc_run(SS_DEVICE_USB, CDC_VID, CDC_PID, Echo_TryReply, 0);
    if (result != SS_OK)
    {
        /* Replace with a local diagnostic or a bounded recovery policy. */
        return;
    }
}
