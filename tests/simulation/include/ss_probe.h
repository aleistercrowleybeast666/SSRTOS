#ifndef __SS_PROBE_H
#define __SS_PROBE_H
#include <stdint.h>

_Noreturn void ss_arch_simulation_end(uint32_t result);

static _Noreturn void Probe_Finish(uint32_t code, const char *message)
{
    (void)message;
    ss_arch_simulation_end(code);
}
#endif
