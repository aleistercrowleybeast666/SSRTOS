#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_test.h"

#if !SS_SIMULATION
#error "No target image for record checks"
#endif

typedef struct
{
    SsStorageVolume volume;
    uint32_t round;
    uint32_t calls;
} AuditContext;

static uint32_t Audit_Read32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8u) |
           ((uint32_t)p[2] << 16u) | ((uint32_t)p[3] << 24u);
}

static void Audit_CheckHeader(const SsStorageOp *op, uint32_t n, uint32_t code)
{
    const uint32_t kinds[] = {SS_DIAGNOSTIC_LOG, SS_DIAGNOSTIC_FAULT, SS_DIAGNOSTIC_BINARY};
    if (Audit_Read32(op->data) != kinds[op->file] || Audit_Read32(op->data + 4u) != code)
    {
        ss_arch_simulation_end(30u);
    }
    if (op->file == 1u && (Audit_Read32(op->data + 12u) != sizeof(SsFault) ||
        Audit_Read32(op->data + 16u) != 6u || Audit_Read32(op->data + 28u) != n / 8u + 1u))
    {
        ss_arch_simulation_end(31u);
    }
}

static SsStorageResult Audit_Commit(void *context, SsStoragePhase phase,
                                     const SsStorageOp *op, uint8_t *output)
{
    AuditContext *state = context;
    const uint32_t n = state->round;
    const uint32_t first = n % 8u == 3u ? 1u : 0u;
    const uint32_t index = state->calls / 2u;
    const uint32_t half = state->calls % 2u;
    const uint32_t file = index < first ? 1u : (index == first ? 2u : 0u);
    const uint32_t code = file == 0u ? n * 4u + index - first : n;
    if (phase != SS_STORAGE_BEGIN || op->action != SS_STORAGE_WRITE ||
        op->length != 32u || op->file != file || op->offset % 64u != half * 32u)
    {
        ss_arch_simulation_end(32u);
    }
    if (half == 0u) { Audit_CheckHeader(op, n, code); }
    ++state->calls;
    if (file == 0u && code == 25u && half == 1u)
    {
        /* Exactly one log stops after the first half. No automatic retry. */
        return SS_STORAGE_NO_SPACE;
    }
    return ss_service_storage_memory_step(&state->volume, phase, op, output);
}

static void Audit_CheckResults(AuditContext *state)
{
    const uint32_t n = state->round;
    const uint32_t partial = n < 6u ? 0u : 1u;
    SsStoreStats logs, faults, data;
    if (ss_service_store_stats(0u, &logs) != SS_STORAGE_OK ||
        ss_service_store_stats(1u, &faults) != SS_STORAGE_OK ||
        ss_service_store_stats(2u, &data) != SS_STORAGE_OK)
    {
        ss_arch_simulation_end(33u);
    }
    if (logs.written != n * 2u - partial || logs.errors != partial ||
        logs.partial != partial || logs.next_slot != (n * 2u) % 4u)
    {
        ss_arch_simulation_end(34u);
    }
    if (data.written != n || data.next_slot != n % 4u || faults.written != (n + 5u) / 8u ||
        faults.errors + data.errors + data.expired + faults.expired + logs.expired != 0u)
    {
        ss_arch_simulation_end(35u);
    }
    const uint8_t *saved = state->volume.files[2].ram + ((n - 1u) % 4u) * 64u;
    if (Audit_Read32(saved + 8u) != n || Audit_Read32(saved + 12u) != SS_DIAGNOSTIC_BYTES)
    {
        ss_arch_simulation_end(36u);
    }
    for (uint32_t i = 0u; i < SS_DIAGNOSTIC_BYTES; ++i)
    {
        if (saved[16u + i] != (uint8_t)(n + i)) { ss_arch_simulation_end(37u); }
    }
}

void Audit_Run(void)
{
    uint8_t *memory = ss_service_store_buffer();
    const SsStorageFile files[] = {
        {.ram = memory, .size = 256u}, {.ram = memory + 256u, .size = 256u},
        {.ram = memory + 512u, .size = 256u}
    };
    AuditContext state = {.volume = {.files = files, .count = 3u}};
    for (uint32_t n = 1u; ; ++n)
    {
        state.round = n;
        state.calls = 0u;
        for (uint32_t i = 0u; i < 8u; ++i)
        {
            (void)ss_service_store_advance_try(Audit_Commit, &state);
        }
        if (state.calls != (n % 8u == 3u ? 8u : 6u)) { ss_arch_simulation_end(38u); }
        Audit_CheckResults(&state);
        SsDelivery sent;
        if (ss_app_port_write(SS_PORT_COUNT, n, &sent) != SS_OK) { ss_arch_simulation_end(39u); }
        (void)ss_kernel_job_complete();
    }
}
