/* Exercise the actual C console loop. The UART and service calls are host fixtures. */
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "ss_service.h"

#include <assert.h>
#include <stdlib.h>
#include <string.h>

void Console_Run(void);

static struct
{
    SsTick tick;
    uint32_t attempts;
    uint32_t sleeps;
    uint32_t received;
    uint32_t executed;
    uint32_t sent;
    char output[512];
} s_console;

SsTick ss_kernel_time_now(void)
{
    return s_console.tick;
}

SsResult ss_kernel_time_sleep(SsTick count)
{
    assert(count == 1u);
    ++s_console.sleeps;
    s_console.tick += count;
    return SS_OK;
}

SsResult ss_driver_uart_send_try(SsId id, uint32_t byte)
{
    assert(id == SS_DEVICE_USART2 && byte <= UINT8_MAX);
    ++s_console.attempts;
    /* Greeting times out at 50 ticks across wrap. First CR reaches the UART
     * at 49 ticks. The retry loop must not duplicate any delivered byte. */
    if (s_console.attempts <= 99u)
    {
        assert(byte == (s_console.attempts <= 50u ? 'S' : '\r'));
        ++s_console.tick;
        return SS_WOULD_BLOCK;
    }
    assert(s_console.sent + 1u < sizeof(s_console.output));
    s_console.output[s_console.sent++] = (char)byte;
    return SS_OK;
}

SsResult ss_service_shell_execute(const char *line, char *out, uint32_t capacity)
{
    static const SsResult results[] = {
        SS_OK, SS_OK, SS_DENIED, SS_STATE, SS_TIMEOUT, SS_OVERFLOW, SS_UNSUPPORTED, SS_INVALID
    };
    const uint32_t id = s_console.executed++;
    assert(id < sizeof(results) / sizeof(results[0]));
    assert(line[0] == (char)('A' + id) && line[1] == '\0');
    assert(capacity >= 5u);
    strcpy(out, id == 0u ? "yes\n" : "");
    return results[id];
}

static void Console_CheckTranscript(void)
{
    static const char expected[] =
        "\r\nyes\nss> \r\nok\r\nss> \r\ndenied\r\nss> \r\nwrong state\r\nss> "
        "\r\ntimeout\r\nss> \r\noverflow\r\nss> \r\nunknown command\r\nss> "
        "\r\ncommand failed\r\nss> \r\noverflow\r\nss> \r\noverflow\r\nss> "
        "\r\noverflow\r\nss> \r\noverflow\r\nss> ";
    assert(s_console.executed == 8u && s_console.sleeps == 2u);
    assert(s_console.sent == sizeof(expected) - 1u);
    assert(s_console.attempts == 99u + s_console.sent);
    assert(memcmp(expected, s_console.output, sizeof(expected)) == 0);
}

SsResult ss_driver_uart_receive_try(SsId id, uint32_t *byte)
{
    static const int samples[] = {
        '\r', 8, 'x', 127, 'A', SS_WOULD_BLOCK, '\r', '\n', 'B', 'x', 8, '\n',
        'C', '\n', 'D', '\n', 'E', '\n', 'F', '\n', 'G', '\n', 'H', '\n',
        128, '\n', 'x', SS_IO, '\n', 0, 'X', '\n'
    };
    const uint32_t i = s_console.received++;
    const uint32_t count = (uint32_t)(sizeof(samples) / sizeof(samples[0]));
    assert(id == SS_DEVICE_USART2 && byte);
    if (i == 0u)
    {
        assert(s_console.attempts == 50u && s_console.tick == 47u);
    }
    if (i == count + 113u)
    {
        Console_CheckTranscript();
        exit(EXIT_SUCCESS);
    }
    /* One byte past line capacity must drop the entire request. */
    const int sample = i < count ? samples[i] : (i == count + 112u ? '\n' : 'q');
    if (sample < 0)
    {
        return (SsResult)sample;
    }
    *byte = (uint32_t)sample;
    return SS_OK;
}

int main(void)
{
    s_console.tick = UINT32_MAX - 2u;
    Console_Run();
    return EXIT_FAILURE;
}
