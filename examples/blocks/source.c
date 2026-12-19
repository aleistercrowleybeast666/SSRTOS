/* The block address is saved only as a number to check the transfer.
 * Access payload bytes exclusively through a fresh, currently owned view. */
#include "ss_comm.h"
#include "ss_kernel.h"
#include "ss_config.h"
#include "ss_test.h"

typedef struct
{
    uint32_t magic;
    uint32_t version;
    uint32_t failure;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t messages;
    uint32_t checks;
    uint32_t commit;
} BlocksReport;

static volatile BlocksReport s_blocks_report;

static _Noreturn void Source_Fail(uint32_t code)
{
    s_blocks_report.failure = code;
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    for (;;) { (void)ss_kernel_time_sleep(1000u); }
#endif
}

static void Source_StoreU32(uint8_t *data, uint32_t value)
{
    for (uint32_t i = 0u; i < 4u; ++i) { data[i] = (uint8_t)(value >> (8u * i)); }
}

static uint64_t Source_GetGeneration(SsBlockHandle handle)
{
    return ((uint64_t)handle.generation_hi << 32u) | handle.generation_lo;
}

static void Source_CheckOwnership(void)
{
    SsBlockHandle first, next, other;
    SsBlockView view;
    uint32_t bits;
    if (ss_comm_pool_acquire_try(SS_IPC_SPARE, NULL) != SS_DENIED ||
        ss_comm_pool_receive_try(SS_IPC_SPARE, &first) != SS_EMPTY ||
        ss_comm_pool_acquire_try(SS_IPC_SPARE, &first) != SS_OK ||
        ss_comm_pool_acquire_try(SS_IPC_SPARE, &next) != SS_EXHAUSTED ||
        ss_comm_pool_view(SS_IPC_SPARE, &first, &view) != SS_OK || view.len != 16u)
    {
        Source_Fail(1u);
    }
    view.data[15] = 0x55u;
    other = first;
    other.generation_hi ^= 1u;
    if (ss_comm_pool_release(SS_IPC_SPARE, &other) != SS_STALE) { Source_Fail(14u); }
    other = first;
    other.owner = SS_THREAD_TRANSFORM_RUN;
    if (ss_comm_pool_view(SS_IPC_SPARE, &first, NULL) != SS_DENIED ||
        ss_comm_pool_view(SS_IPC_SAMPLES, &first, &view) != SS_INVALID ||
        ss_comm_pool_release(SS_IPC_SPARE, &other) != SS_DENIED ||
        ss_comm_pool_send_try(SS_IPC_SPARE, &first, SS_CORE_INVALID_ID) != SS_INVALID ||
        ss_comm_pool_send_try(SS_IPC_SPARE, &first, SS_THREAD_SOURCE_RUN) != SS_OK ||
        ss_comm_pool_view(SS_IPC_SPARE, &first, &view) != SS_STALE ||
        ss_comm_waitset_wait(SS_IPC_READY, &bits, 0u) != SS_OK || bits != 2u ||
        ss_comm_pool_receive_try(SS_IPC_SPARE, &next) != SS_OK ||
        Source_GetGeneration(first) + 1u != Source_GetGeneration(next) || first.slot != next.slot ||
        ss_comm_pool_view(SS_IPC_SPARE, &next, &view) != SS_OK || view.data[15] != 0x55u ||
        ss_comm_pool_release(SS_IPC_SPARE, &next) != SS_OK ||
        ss_comm_pool_release(SS_IPC_SPARE, &next) != SS_STALE)
    {
        Source_Fail(2u);
    }
    if (ss_comm_pool_acquire_try(SS_IPC_SPARE, &other) != SS_OK ||
        ss_comm_pool_view(SS_IPC_SPARE, &other, &view) != SS_OK || view.data[15] != 0u ||
        ss_comm_pool_release(SS_IPC_SPARE, &first) != SS_STALE ||
        ss_comm_pool_release(SS_IPC_SPARE, &other) != SS_OK)
    {
        Source_Fail(3u);
    }
}

static void Source_Exchange(uint32_t round)
{
    uint64_t previous[3];
    uint32_t base[3], bits;
    SsBlockHandle block;
    SsBlockView view;
    for (uint32_t i = 0u; i < 3u; ++i)
    {
        if (ss_comm_pool_acquire_try(SS_IPC_SAMPLES, &block) != SS_OK ||
            ss_comm_pool_view(SS_IPC_SAMPLES, &block, &view) != SS_OK ||
            view.len != 64u || block.owner != SS_THREAD_SOURCE_RUN || block.slot != i)
        {
            Source_Fail(4u);
        }
        previous[i] = Source_GetGeneration(block);
        base[i] = (uint32_t)(uintptr_t)view.data;
        if (i > 0u && base[i] != base[i - 1u] + 64u) { Source_Fail(5u); }
        const uint32_t sequence = 3u * round + i;
        for (uint32_t j = 0u; j < 64u; ++j)
        {
            if (view.data[j] != 0u) { Source_Fail(6u); }
            view.data[j] = (uint8_t)(sequence + j);
        }
        Source_StoreU32(view.data, sequence);
        Source_StoreU32(view.data + 4u, base[i]);
        if (ss_comm_pool_send_try(SS_IPC_SAMPLES, &block, SS_THREAD_TRANSFORM_RUN) != SS_OK ||
            ss_comm_pool_release(SS_IPC_SAMPLES, &block) != SS_STALE)
        {
            Source_Fail(7u);
        }
    }
    if (ss_comm_pool_acquire_try(SS_IPC_SAMPLES, &block) != SS_EXHAUSTED ||
        ss_comm_waitset_wait(SS_IPC_READY, &bits, 0u) != SS_WOULD_BLOCK || bits != 0u)
    {
        Source_Fail(8u);
    }
    for (uint32_t i = 0u; i < 3u; ++i)
    {
        if (ss_comm_waitset_wait(SS_IPC_READY, &bits, 200u) != SS_OK || bits != 1u ||
            ss_comm_pool_receive_try(SS_IPC_SAMPLES, &block) != SS_OK ||
            block.slot != i || Source_GetGeneration(block) != previous[i] + 2u ||
            ss_comm_pool_view(SS_IPC_SAMPLES, &block, &view) != SS_OK ||
            (uint32_t)(uintptr_t)view.data != base[i] || view.len != 64u)
        {
            Source_Fail(9u);
        }
        for (uint32_t j = 8u; j < 64u; ++j)
        {
            if (view.data[j] != (uint8_t)((3u * round + i + j) ^ 0x5au)) { Source_Fail(10u); }
        }
        if (ss_comm_pool_release(SS_IPC_SAMPLES, &block) != SS_OK) { Source_Fail(11u); }
    }
}

void Source_Run(void)
{
    s_blocks_report.magic = UINT32_C(0x5353424c);
    s_blocks_report.version = 1u;
    Source_CheckOwnership();
    for (uint32_t round = 0u; ; ++round)
    {
        Source_Exchange(round);
        s_blocks_report.rounds = round + 1u;
        s_blocks_report.ticks = ss_kernel_time_now();
        s_blocks_report.messages = 3u * (round + 1u);
        s_blocks_report.checks = 0xffu;
        __asm__ volatile("dmb" ::: "memory");
        s_blocks_report.commit = round + 1u;
#if SS_SIMULATION
        if (round == 255u) { ss_arch_simulation_end(0u); }
#endif
        if (ss_kernel_time_sleep(1u) != SS_OK) { Source_Fail(12u); }
    }
}
