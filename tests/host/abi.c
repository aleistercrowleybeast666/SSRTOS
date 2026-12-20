#include "ss_core.h"
#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_app.h"
#include "ss_protection.h"
#include "ss_dynamic.h"
#include "ss_driver.h"
#include "ss_service.h"

_Static_assert(sizeof(SsTimerField)==4 && SS_TIMER_UPDATED==4, "internal timer field ABI");
_Static_assert(sizeof(SsBusRequest) == 76 && _Alignof(SsBusRequest) == 4, "bus request ABI");
_Static_assert(offsetof(SsBusRequest, generation) == 8 && offsetof(SsBusRequest, data) == 12, "bus fields");
_Static_assert(sizeof(SsDriverPacket) == 68 && _Alignof(SsDriverPacket) == 4, "driver response ABI");
_Static_assert(offsetof(SsDriverPacket, data) == 4 && SS_DRIVER_PACKET_BYTES == 64, "response bytes");
_Static_assert(sizeof(SsCanFdPayload)==68 && offsetof(SsCanFdPayload, data)==4, "CAN FD payload ABI");
_Static_assert(sizeof(SsFault)==40 && sizeof(SsSample)==20, "fault and sample ABI");
_Static_assert(sizeof(SsAppStatus)==12 && sizeof(SsDelivery)==12, "status ABI");

_Static_assert(sizeof(SsBlockHandle) == 12 && offsetof(SsBlockHandle, generation_hi) == 8, "block lease ABI");
_Static_assert(_Alignof(SsBlockHandle) == 4, "block handle word alignment");
#if UINTPTR_MAX == UINT32_MAX
_Static_assert(sizeof(SsBlockView) == 8 && offsetof(SsBlockView, len) == 4, "block view ABI");
#endif
_Static_assert(offsetof(SsHandle, generation) == 4, "generation offset");
_Static_assert(_Alignof(SsHandle) == 4, "handle alignment");
_Static_assert(sizeof(SsRegion) == 8, "region size");
_Static_assert(SS_INVALID == -1 && SS_IO == -20, "result values");

int main(void)
{
    return 0;
}
