#include "max6675.h"
#include "ss_driver.h"

#define MAX6675_OPEN_MASK 0x0004u
#define MAX6675_FIXED_ZERO_MASK 0x8002u
#define MAX6675_VALUE_SHIFT 3u

Max6675ReadResult Max6675_ReadQuarterDegrees(SsId spi, uint32_t chip_select, uint16_t *quarter_degrees)
{
    uint32_t frame = 0;
    if (quarter_degrees == NULL)
    {
        return MAX6675_INVALID;
    }
    if (ss_driver_spi_transfer_word(spi, chip_select, 0, &frame) != SS_OK)
    {
        return MAX6675_IO_ERROR;
    }
    if (frame > UINT16_MAX || (frame & MAX6675_FIXED_ZERO_MASK) != 0)
    {
        return MAX6675_FRAME_ERROR;
    }
    if ((frame & MAX6675_OPEN_MASK) != 0)
    {
        return MAX6675_OPEN;
    }
    *quarter_degrees = (uint16_t)(frame >> MAX6675_VALUE_SHIFT);
    return MAX6675_OK;
}
