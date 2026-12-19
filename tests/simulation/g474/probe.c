#ifndef __ARM_FP
#error Cortex-M4F probe requires FP instructions
#endif
#include "ss_context_probe.h"

void Probe_High(void)
{
    Context_RunHigh("G474 Cortex-M4F proxy, integer and FP context x256");
}

void Probe_Low(void)
{
    Context_RunLow();
}
