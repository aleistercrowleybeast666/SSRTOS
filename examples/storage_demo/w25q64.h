#ifndef __W25Q64_H
#define __W25Q64_H
#include "ss_core.h"

#define NOR_BASE UINT32_C(0x007ff000)
#define NOR_BYTES UINT32_C(4096)
#define NOR_BLOCK UINT32_C(16)
#define NOR_BLANK UINT32_C(1)
#define NOR_MARKED UINT32_C(2)
#define NOR_OTHER UINT32_C(3)

typedef struct
{
    uint32_t magic, version, failure, rounds, ticks, jedec, signature, commit;
    uint32_t density, parameter, offset, status1, status2, status3;
    uint32_t before, after, bytes_read, stage, programs, erases, elapsed, end_commit;
} NorReport;

_Static_assert(sizeof(NorReport) == 88u, "report layout");

SsResult Nor_Identify(SsId controller, NorReport *report);
SsResult Nor_ReadStatus(NorReport *report);
SsResult Nor_InspectSector(uint32_t *state, uint32_t *total);
SsResult Nor_RunAction(NorReport *report);
const uint8_t *Nor_Marker(void);

#endif
