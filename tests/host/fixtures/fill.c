#include <stdint.h>

typedef enum
{
    FILL_OK = 0,
    FILL_ABI_ERROR = 1,
    FILL_RANGE_ERROR = 2
} FillCheckResult;

extern FillCheckResult Fill_CheckCall(volatile uint32_t *output, uint32_t blocks, uint32_t value, uint32_t mask);

static _Noreturn void Test_Exit(FillCheckResult result)
{
    const uint32_t args[] = {0x20026u, (uint32_t)result};
    register uint32_t op __asm__("r0") = 0x20u;
    register const uint32_t *data __asm__("r1") = args;
    __asm__ volatile("bkpt #0xab" : : "r"(op), "r"(data) : "memory");
    for (;;) { }
}

static FillCheckResult Fill_CheckRange(uint32_t blocks, uint32_t value, uint32_t mask)
{
    volatile uint32_t *const ram = (volatile uint32_t *)0x20000000u;
    const uint32_t first = 8u + mask;
    const uint32_t end = first + 8u * blocks;
    const uint32_t sentinel = UINT32_C(0x14fad8b6);
    for (uint32_t i = 0; i < end + 8u; ++i) { ram[i] = sentinel; }
    if (Fill_CheckCall(&ram[first], blocks, value, mask) != FILL_OK) { return FILL_ABI_ERROR; }
    for (uint32_t i = 0; i < end + 8u; ++i)
    {
        const uint32_t expected = (i >= first && i < end) ? value : sentinel;
        if (ram[i] != expected) { return FILL_RANGE_ERROR; }
    }
    return FILL_OK;
}

_Noreturn void Test_Run(void)
{
    static const uint32_t values[] = {0u, UINT32_C(0xa5a5a5a5), UINT32_C(0x98765432)};
    static const uint32_t sizes[] = {0, 1, 2, 3, 7, 8, 9, 16, 17, 127, 128, 129, 511, 1024, 2048};
    for (uint32_t i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i)
    {
        for (uint32_t j = 0; j < sizeof(values) / sizeof(values[0]); ++j)
        {
            for (uint32_t mask = 0; mask <= 1u; ++mask)
            {
                FillCheckResult result = Fill_CheckRange(sizes[i], values[j], mask);
                if (result != FILL_OK) { Test_Exit(result); }
            }
        }
    }
    Test_Exit(FILL_OK);
}
