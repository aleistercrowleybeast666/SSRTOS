#include "echo.h"
#include "ss_driver.h"

#define ECHO_CHIP_SELECT 0u

SsResult Echo_Exchange(SsId controller, uint8_t sequence)
{
    uint32_t reply = 0u;
    const SsResult transfer = ss_driver_spi_transfer_word(
        controller, ECHO_CHIP_SELECT, Echo_MakeWord(sequence), &reply);
    if (transfer != SS_OK) { return transfer; }
    return Echo_CheckWord(sequence, reply);
}
