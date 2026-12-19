#ifndef __SS_PROTECTION_H
#define __SS_PROTECTION_H

#include "ss_core.h"

typedef struct
{
    uint32_t kind;
    uint32_t app;
    uint32_t thread;
    uint32_t generation;
    uint32_t tick;
    uint32_t pc;
    uint32_t sp;
    uint32_t status;
    uint32_t address;
    uint32_t exception_return;
} SsFault;

#define SS_DRIVER_READ 1u
#define SS_DRIVER_WRITE 2u
#define SS_DRIVER_CONFIGURE 4u
#define SS_DRIVER_MANAGE 8u
#define SS_DRIVER_RESET 16u
#define SS_DRIVER_DMA 32u
#ifdef __cplusplus
extern "C" {
#endif
SsResult ss_kernel_fault_read(uint32_t age, SsFault *out);
SsResult ss_driver_device_check(SsId device, uint32_t rights, uint32_t first, uint32_t last);
#ifdef __cplusplus
}
#endif
#endif
