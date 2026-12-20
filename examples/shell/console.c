#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "ss_service.h"

static SsResult Console_Send(const char *text)
{
    while (*text)
    {
        const SsTick start = ss_kernel_time_now();
        SsResult status;
        do
        {
            status = ss_driver_uart_send_try(SS_DEVICE_USART2, (uint8_t)*text);
        } while (status == SS_WOULD_BLOCK && ss_kernel_time_now() - start < 50u);
        if (status != SS_OK)
        {
            return status;
        }
        ++text;
    }
    return SS_OK;
}

void Console_Run(void)
{
    char line[112];
    char output[2048];
    uint32_t length = 0;
    int discard = 0;
    (void)Console_Send("SSRTOS console 0.1\r\nss> ");
    for (;;)
    {
        uint32_t byte;
        const SsResult read = ss_driver_uart_receive_try(SS_DEVICE_USART2, &byte);
        if (read != SS_OK)
        {
            /* A FIFO gap is reported after its valid prefix. Never join
             * that prefix to bytes received after the receiver rearms. */
            if (read != SS_WOULD_BLOCK)
            {
                length = 0;
                discard = 1;
            }
            (void)ss_kernel_time_sleep(1u);
            continue;
        }
        if (byte == '\r' || byte == '\n')
        {
            if (length == 0u && !discard)
            {
                continue;
            }
            line[length] = '\0';
            length = 0;
            (void)Console_Send("\r\n");
            const SsResult result = discard ? SS_OVERFLOW : ss_service_shell_execute(line, output, sizeof(output));
            discard = 0;
            if (result == SS_OK)
            {
                (void)Console_Send(output[0] ? output : "ok\r\n");
            }
            else
            {
                switch (result)
                {
                    case SS_DENIED: (void)Console_Send("denied\r\n"); break;
                    case SS_STATE: (void)Console_Send("wrong state\r\n"); break;
                    case SS_TIMEOUT: (void)Console_Send("timeout\r\n"); break;
                    case SS_OVERFLOW: (void)Console_Send("overflow\r\n"); break;
                    case SS_UNSUPPORTED: (void)Console_Send("unknown command\r\n"); break;
                    default: (void)Console_Send("command failed\r\n"); break;
                }
            }
            (void)Console_Send("ss> ");
        }
        else if (byte == 127u || byte == 8u)
        {
            if (length)
            {
                --length;
            }
        }
        else if (length < sizeof(line) - 1u && byte >= 32u && byte <= 126u)
        {
            line[length++] = (char)byte;
        }
        else
        {
            discard = 1;
        }
    }
}
