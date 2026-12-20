/* Host-only UART stream and execution sink shared by both console applications. */
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "ss_service.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

SsTick ss_kernel_time_now(void)
{
    return 0;
}

SsResult ss_kernel_time_sleep(SsTick ticks)
{
    assert(ticks == 1u);
    return SS_OK;
}

SsResult ss_driver_uart_send_try(SsId id, uint32_t byte)
{
    assert(id == SS_DEVICE_USART2 && byte <= UINT8_MAX);
    return SS_OK;
}

SsResult ss_driver_uart_receive_try(SsId id, uint32_t *byte)
{
    int sample;
    assert(id == SS_DEVICE_USART2 && byte != NULL);
    const int count = scanf("%d", &sample);
    if (count == EOF && feof(stdin))
    {
        exit(EXIT_SUCCESS);
    }
    assert(count == 1 && sample <= UINT8_MAX);
    if (sample < 0)
    {
        assert(sample == SS_WOULD_BLOCK || sample == SS_IO || sample == SS_OVERFLOW || sample == SS_STATE);
        return (SsResult)sample;
    }
    *byte = (uint32_t)sample;
    return SS_OK;
}

SsResult ss_service_shell_execute(const char *line, char *out, uint32_t capacity)
{
    assert(line != NULL && out != NULL && capacity > 0u && strlen(line) <= 111u);
    puts(line);
    out[0] = '\0';
    return SS_OK;
}

#ifndef SS_RUST_CONSOLE
void Console_Run(void);

int main(void)
{
    Console_Run();
    return EXIT_FAILURE;
}
#endif
