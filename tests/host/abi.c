#include "ss_core.h"

_Static_assert(offsetof(SsHandle, generation) == 4, "generation offset");
_Static_assert(_Alignof(SsHandle) == 4, "handle alignment");
_Static_assert(sizeof(SsRegion) == 8, "region size");
_Static_assert(SS_INVALID == -1 && SS_IO == -20, "result values");

int main(void)
{
    return 0;
}
