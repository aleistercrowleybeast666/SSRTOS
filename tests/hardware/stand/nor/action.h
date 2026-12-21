#ifndef __ACTION_H
#define __ACTION_H

#include "w25q64.h"

#if !defined(NOR_STAGE) || (NOR_STAGE != 1 && NOR_STAGE != 2)
#error "Generate a single-purpose test with nor_fixture.py"
#endif

_Static_assert(NOR_BASE == 0x7000u && NOR_BYTES == 4096u && NOR_BLOCK == 16u,
               "fixed empty test sector only");

SsResult Nor_SetLatch(uint32_t enabled);
SsResult Nor_ChangeSector(void);

#endif
