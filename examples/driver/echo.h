#ifndef __ECHO_H
#define __ECHO_H

#include "ss_core.h"

uint16_t Echo_MakeWord(uint8_t sequence);
SsResult Echo_CheckPattern(void);
SsResult Echo_CheckWord(uint32_t sequence, uint32_t received);
SsResult Echo_Exchange(SsId controller, uint8_t sequence);

#endif
