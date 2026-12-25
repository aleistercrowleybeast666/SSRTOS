#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_test.h"

#if !SS_SIMULATION
#error "No target image for fault injection"
#endif

static SsStorageResult Card_Transfer(void *context, SsStoragePhase phase,
                                    const SsStorageOp *op, uint8_t *output)
{
    if (phase != SS_STORAGE_BEGIN || op->length != 1u || op->action != SS_STORAGE_WRITE)
    {
        ss_arch_simulation_end(21u);
    }
    if (op->data[0] % 8u == 2u) { __asm__ volatile("udf #0"); }
    return ss_service_storage_memory_step(context, phase, op, output);
}

void Card_Run(void)
{
    uint8_t *memory = ss_service_store_buffer();
    const SsStorageFile files[] = {{.ram = memory, .size = SS_STORAGE_BUFFER_BYTES}};
    SsStorageVolume volume = {.files = files, .count = 1u};
    if (memory[0] != 0u) { ss_arch_simulation_end(22u); }
    for (;;)
    {
        (void)ss_service_store_advance_try(Card_Transfer, &volume);
        (void)ss_kernel_job_complete();
    }
}
