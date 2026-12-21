#ifndef __LFS_TRIAL_H
#define __LFS_TRIAL_H

#include "w25q64.h"

#if !defined(NOR_STAGE) || NOR_STAGE < 5 || NOR_STAGE > 8
#error "Generate a single fixed operation using the NOR fixture"
#endif

_Static_assert(NOR_BASE == 0x6000u && NOR_BYTES == 8192u && NOR_BLOCK == 16u, "fixed scratch");

SsResult Trial_Run(SsId device, NorReport *report);
SsResult Flash_ReadBlock(uint32_t offset, uint8_t data[NOR_BLOCK]);
#if NOR_STAGE == 5
SsResult Flash_WriteBlock(NorReport *report, uint32_t offset, const uint8_t data[NOR_BLOCK]);
#elif NOR_STAGE == 7
SsResult Flash_EraseSector(NorReport *report, uint32_t offset);
#endif

#endif
