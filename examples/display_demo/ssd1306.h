#ifndef __SSD1306_H
#define __SSD1306_H
#include "ss_core.h"

typedef struct
{
    SsId controller;
    uint32_t address;
    uint32_t transfers;
    uint32_t data_bytes;
    uint32_t nonzero;
    SsTick opened;
    SsTick closed;
    SsResult last_off;
} Ssd1306Panel;

/* Caller owns this state and an exclusive, write-only 0x3c grant. */
SsResult Ssd1306_ShowOnce(Ssd1306Panel *panel);

#endif
