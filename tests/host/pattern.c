#include "echo.h"
#include <assert.h>

int main(void)
{
    assert(Echo_CheckPattern() == SS_OK);
    for (uint32_t word = 0u; word <= UINT16_MAX; ++word)
    {
        const uint8_t high = (uint8_t)(word / 256u);
        const uint8_t low = (uint8_t)word;
        const SsResult expected = ((uint32_t)low + high == UINT8_MAX) ? SS_OK : SS_IO;
        assert(Echo_CheckWord(high, word) == expected);
        assert(Echo_CheckWord((uint8_t)(high + 1u), word) != SS_OK);
    }
    assert(Echo_CheckWord(UINT8_MAX + 1u, 0xffu) == SS_INVALID);
    assert(Echo_CheckWord(UINT32_MAX, UINT32_MAX) == SS_INVALID);
    assert(Echo_CheckWord(0u, UINT32_MAX) == SS_INVALID);
    assert(Echo_CheckWord(0u, UINT16_MAX + 1u) == SS_INVALID);
    return 0;
}
