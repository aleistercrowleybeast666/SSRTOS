#include "max6675.h"
#include "ss_driver.h"
#include <assert.h>

static uint32_t frame;
static SsResult result;

SsResult ss_driver_spi_transfer_word(SsId spi, uint32_t cs, uint32_t tx, uint32_t *rx)
{
    assert(spi == 0 && cs == 0 && tx == 0 && rx != NULL);
    *rx = frame;
    return result;
}

int main(void)
{
    uint16_t q2 = 0;
    frame = 101u << 3;
    assert(Max6675_ReadQuarterDegrees(0, 0, &q2) == MAX6675_OK && q2 == 101);
    frame = 4;
    assert(Max6675_ReadQuarterDegrees(0, 0, &q2) == MAX6675_OPEN && q2 == 101);
    frame = 2;
    assert(Max6675_ReadQuarterDegrees(0, 0, &q2) == MAX6675_FRAME_ERROR);
    result = SS_TIMEOUT;
    assert(Max6675_ReadQuarterDegrees(0, 0, &q2) == MAX6675_IO_ERROR);
    assert(Max6675_ReadQuarterDegrees(0, 0, NULL) == MAX6675_INVALID);
    result = SS_OK;
    for (frame = 0; frame <= UINT16_MAX; ++frame)
    {
        q2 = UINT16_MAX;
        const Max6675ReadResult status = Max6675_ReadQuarterDegrees(0, 0, &q2);
        if ((frame & 0x8002u) != 0 || (frame & 4u) != 0)
        {
            assert(status == ((frame & 0x8002u) != 0 ? MAX6675_FRAME_ERROR : MAX6675_OPEN));
            assert(q2 == UINT16_MAX);
        }
        else
        {
            assert(status == MAX6675_OK && q2 == frame / 8u);
        }
    }
    assert(Max6675_ReadQuarterDegrees(0, 0, &q2) == MAX6675_FRAME_ERROR);
    return 0;
}
