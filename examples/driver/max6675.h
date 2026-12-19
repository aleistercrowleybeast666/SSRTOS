#ifndef __MAX6675_H
#define __MAX6675_H

#include "ss_core.h"

typedef enum
{
    MAX6675_OK,
    MAX6675_INVALID,
    MAX6675_OPEN,
    MAX6675_FRAME_ERROR,
    MAX6675_IO_ERROR
} Max6675ReadResult;

SsResult Max6675_WaitConversion(void);
Max6675ReadResult Max6675_ReadQuarterDegrees(SsId spi, uint32_t chip_select, uint16_t *quarter_degrees);

#endif
