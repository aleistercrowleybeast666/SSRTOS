#include "w25q64.h"

/* The normal example only observes. Test commands live outside the SDK example. */
SsResult Nor_RunAction(NorReport *report)
{
    return report->stage == 0u ? SS_OK : SS_INVALID;
}
