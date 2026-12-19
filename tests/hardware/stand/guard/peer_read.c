#include "ss_kernel.h"
#include "stand_plan.h"

void PeerProbe_Run(void)
{
    (void)*(volatile const uint32_t *)STAND_PEER_BASE;
}
