#ifdef __ARM_FP
#error Cortex-M3 must use soft float
#endif
#include "ss_context_probe.h"

void Probe_High(void)
{
    Context_RunHigh("F103 Cortex-M3 proxy, integer context x256");
}

void Probe_Low(void)
{
    Context_RunLow();
}
