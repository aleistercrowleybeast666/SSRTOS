#ifndef __SS_PROBE_H
#define __SS_PROBE_H
#include <stdint.h>

static void Probe_HostCall(uint32_t op, const void *data)
{
    register uint32_t r0 __asm__("r0") = op;
    register const void *r1 __asm__("r1") = data;
    __asm__ volatile("bkpt 0xab" : "+r"(r0), "+r"(r1) : : "memory");
}

static _Noreturn void Probe_Finish(uint32_t code, const char *message)
{
    const uint32_t result[] = {0x20026u, code};
    Probe_HostCall(4, code == 0 ? "PASS SSRTOS " : "FAIL SSRTOS ");
    Probe_HostCall(4, message);
    Probe_HostCall(4, "\n");
    Probe_HostCall(0x20u, result);
    for (;;) {}
}
#endif
