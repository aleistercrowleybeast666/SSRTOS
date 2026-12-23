#include "echo.h"

#define ECHO_BYTE_BITS 8u
#define ECHO_COMPLEMENT UINT16_C(0x00ff)
#define ECHO_FIRST_WORD UINT16_C(0x00ff)
#define ECHO_LAST_WORD UINT16_C(0xff00)

uint16_t Echo_MakeWord(uint8_t sequence)
{
    return (uint16_t)(((uint16_t)sequence << ECHO_BYTE_BITS) | (sequence ^ ECHO_COMPLEMENT));
}

SsResult Echo_CheckPattern(void)
{
    const SsResult first = Echo_CheckWord(0u, ECHO_FIRST_WORD);
    if (first != SS_OK) { return first; }
    return Echo_CheckWord(UINT8_MAX, ECHO_LAST_WORD);
}

SsResult Echo_CheckWord(uint32_t sequence, uint32_t received)
{
    if (sequence > UINT8_MAX || received > UINT16_MAX) { return SS_INVALID; }
    return received == Echo_MakeWord((uint8_t)sequence) ? SS_OK : SS_IO;
}
