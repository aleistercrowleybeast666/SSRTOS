#include "ss_driver.h"
#include "ss_config.h"
#include "ss_probe.h"

void Driver_Run(void)
{
    uint32_t out;
    if (ss_driver_uart_send_try(SS_DEVICE_USART2, 'S') != SS_OK)
    {
        Probe_Finish(1, "USART2 TX");
    }
    if (ss_driver_uart_receive_try(SS_DEVICE_USART2, &out) != SS_WOULD_BLOCK)
    {
        Probe_Finish(2, "empty USART2 RX");
    }
    if (ss_driver_flash_read(SS_DEVICE_FLASH, 0x08000000u, &out) != SS_OK || out != 0x20020000u)
    {
        Probe_Finish(3, "flash vector");
    }
    if (ss_driver_flash_read(SS_DEVICE_FLASH, 0x08000004u, &out) != SS_DENIED ||
        ss_driver_uart_send_try(SS_DEVICE_FLASH, 'S') != SS_DENIED ||
        ss_driver_uart_receive_try(SS_DEVICE_USART2, (uint32_t *)0x20000000u) != SS_DENIED)
    {
        Probe_Finish(4, "authorization");
    }
    Probe_Finish(0, "USART TX empty RX flash limits pointer permission");
}
