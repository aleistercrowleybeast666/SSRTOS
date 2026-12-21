/* Test-only STM32H743 / W25Q64JV, 1-1-1, 24-bit address. */
#include "action.h"
#include "quadspi.h"

static SsResult Quad_ConfirmIdle(void)
{
    if ((QUAD_SR & (QUAD_BUSY | QUAD_LEVEL)) != 0u) { return SS_BUSY; }
    if (QUAD_CR != ((63u << 24) | 1u) || QUAD_DCR != ((22u << 16) | (7u << 8)))
    {
        return SS_STATE;
    }
    return SS_OK;
}

static SsResult Quad_WaitComplete(void)
{
    for (uint32_t n = 0u; n < QUAD_POLLS; ++n)
    {
        const uint32_t state = QUAD_SR;
        if ((state & QUAD_TEF) != 0u) { return SS_IO; }
        if ((state & (QUAD_TCF | QUAD_BUSY | QUAD_LEVEL)) == QUAD_TCF)
        {
            QUAD_FCR = QUAD_CLEAR;
            return SS_OK;
        }
    }
    return SS_TIMEOUT;
}

SsResult Nor_SetLatch(uint32_t enabled)
{
    const SsResult result = Quad_ConfirmIdle();
    if (result != SS_OK) { return result; }
    if (enabled > 1u) { return SS_INVALID; }
    QUAD_FCR = QUAD_CLEAR;
    QUAD_CCR = QUAD_INSTRUCTION | (enabled == 1u ? 0x06u : 0x04u);
    return Quad_WaitComplete();
}

SsResult Nor_ChangeSector(void)
{
    const SsResult result = Quad_ConfirmIdle();
    if (result != SS_OK) { return result; }
    QUAD_FCR = QUAD_CLEAR;
#if NOR_STAGE == 1
    const uint8_t *marker = Nor_Marker();
    QUAD_DLR = NOR_BLOCK - 1u;
    QUAD_CCR = QUAD_INSTRUCTION | QUAD_ADDRESS | QUAD_DATA | 0x02u;
    QUAD_AR = NOR_BASE;
    for (uint32_t i = 0u; i < NOR_BLOCK; ++i) { QUAD_DR = marker[i]; }
#else
    QUAD_CCR = QUAD_INSTRUCTION | QUAD_ADDRESS | 0x20u;
    QUAD_AR = NOR_BASE;
#endif
    return Quad_WaitComplete();
}
