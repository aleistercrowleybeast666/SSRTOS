#if !defined(__ARM_FP) || (__ARM_FP & 8) == 0
#error Cortex-M7 probe requires a double-precision FPU target
#endif
#include "ss_context_probe.h"

void Probe_High(void)
{
    Context_RunHigh("H743 Cortex-M7 proxy, integer and FP context x256");
}

void Probe_Low(void)
{
    Context_RunLow();
}
