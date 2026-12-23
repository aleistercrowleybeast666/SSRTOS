/* Standard flat-mode access. The external bus is touched only by the
 * application and never while dispatching the permission check. */
#include "ss_driver.h"

SsResult ss_driver_sdram_read_word(SsId id, uint32_t offset, uint32_t *value)
{
    if (value == 0)
    {
        return SS_INVALID;
    }

    SsRegion region = {offset, sizeof(uint32_t)};
    SsResult result = ss_driver_sdram_window(id, SS_SDRAM_READ, &region);
    if (result == SS_OK)
    {
        *value = *(const volatile uint32_t *)(uintptr_t)region.base;
    }
    return result;
}

SsResult ss_driver_sdram_write_word(SsId id, uint32_t offset, uint32_t value)
{
    SsRegion region = {offset, sizeof(uint32_t)};
    SsResult result = ss_driver_sdram_window(id, SS_SDRAM_WRITE, &region);
    if (result == SS_OK)
    {
        *(volatile uint32_t *)(uintptr_t)region.base = value;
    }
    return result;
}
