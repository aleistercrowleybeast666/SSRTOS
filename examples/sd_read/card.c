#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"

static volatile SsResult s_status = SS_WOULD_BLOCK;
static volatile uint32_t s_reads;
static volatile uint32_t s_has_signature;

void Card_Run(void)
{
    uint8_t sector[512];

    for (;;)
    {
        SsResult status = ss_driver_sd_read_try(SS_DEVICE_SDIO, 0u, sector);
        if (status == SS_WOULD_BLOCK)
        {
            (void)ss_kernel_time_sleep(1u);
            continue;
        }

        s_has_signature = 0u;
        if (status == SS_OK)
        {
            /* This marker alone does not identify a filesystem. */
            s_has_signature = (sector[510] == 0x55u && sector[511] == 0xaau) ? 1u : 0u;
            ++s_reads;
        }
        s_status = status;
        (void)ss_kernel_time_sleep(1000u);
    }
}
