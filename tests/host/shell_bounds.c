/* Exercise the firmware parser with its real generated console tables.
 * Mock only the SVC boundary. Use exact-size allocations so ASan can see
 * every attempted read or write beyond the caller's advertised extent. */
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_service.h"

#include <assert.h>
#include <stdlib.h>
#include <string.h>

static SsTick s_tick;
static SsResult s_status;
static uint32_t s_argument;
static uint32_t s_seed = UINT32_C(0x243f6a88);

static uint32_t Bounds_NextWord(void)
{
    s_seed ^= s_seed << 13;
    s_seed ^= s_seed >> 17;
    s_seed ^= s_seed << 5;
    return s_seed;
}

SsTick ss_kernel_time_now(void)
{
    return s_tick;
}

SsResult ss_kernel_time_sleep(SsTick count)
{
    s_tick += count;
    return SS_OK;
}

SsResult ss_service_shell_query(SsQuery kind, uint32_t index, SsSnapshot *out)
{
    assert(kind <= SS_QUERY_WATCHDOG && index < 2);
    assert(kind != SS_QUERY_TRACE || index == 0);
    for (size_t i = 0; i < 8; ++i)
    {
        out->fields[i] = (i == 7u) ? 0 : UINT32_MAX;
    }
    return s_status;
}

SsResult ss_service_shell_control(SsId target, SsControl control)
{
    assert(target < 2 && control <= SS_CONTROL_RESTART);
    return s_status;
}

SsResult ss_kernel_fault_read(uint32_t age, SsFault *out)
{
    assert(age < 8);
    memset(out, 0xff, sizeof(*out));
    return s_status;
}

SsResult ss_service_log_level_set(uint32_t level)
{
    return level <= 5 ? SS_OK : SS_INVALID;
}

SsResult ss_service_log_read(SsId app, uint32_t age, SsRecord *out)
{
    assert(app < 2 && age < 8);
    memset(out, 0xff, sizeof(*out));
    return s_status;
}

SsResult ss_service_trace_enable(uint32_t enabled)
{
    assert(enabled <= 1);
    return s_status;
}

SsResult ss_service_trace_read(uint32_t age, SsRecord *out)
{
    return ss_service_log_read(0, age, out);
}

SsResult ss_service_watchdog_status(uint32_t *mask)
{
    *mask = UINT32_MAX;
    return s_status;
}

SsResult ss_service_command_submit_try(SsId id, uint32_t argument, uint32_t *ticket)
{
    assert(id < 2);
    *ticket = 7;
    s_argument = argument;
    return SS_OK;
}

SsResult ss_service_command_collect_try(uint32_t ticket, SsResponse *response)
{
    assert(ticket == 7);
    response->status = SS_OK;
    response->value = s_argument;
    return s_status;
}

static SsResult Bounds_Execute(const char *line, uint32_t capacity)
{
    char *out = malloc(capacity ? capacity : 1u);
    assert(out);
    memset(out, 'X', capacity ? capacity : 1u);
    const SsResult result = ss_service_shell_execute(line, out, capacity);
    if (line && capacity)
    {
        assert(memchr(out, 0, capacity));
    }
    else
    {
        assert(result == SS_INVALID && out[0] == 'X');
    }
    free(out);
    return result;
}

static void Bounds_CheckInputs(void)
{
    char limit[112];
    memset(limit, 'a', sizeof(limit));
    assert(Bounds_Execute(limit, 1) == SS_OVERFLOW);
    limit[111] = 0;
    assert(Bounds_Execute(limit, 1) == SS_INVALID);
    assert(Bounds_Execute(NULL, 1) == SS_INVALID);
    assert(ss_service_shell_execute("help", NULL, 1) == SS_INVALID);
    assert(Bounds_Execute("a b c d", 1) == SS_INVALID);
    assert(Bounds_Execute("", 1) == SS_INVALID);
    assert(Bounds_Execute("\t  ", 1) == SS_INVALID);
    assert(Bounds_Execute("sys info\n", 1) == SS_INVALID);
    static const char *const rejected[] = {
        "app start missing", "app do sensor", "app pause", "thread bogus",
        "fault show text", "fault show 8"
    };
    static const char *const unsupported[] = {
        "fault show", "fault list 0", "fault other",
        "sys other", "device other", "comm other", "bus other",
        "work other sensor", "log other sensor", "watchdog other",
        "fs other", "fs other board.txt"
    };
    for (size_t i = 0; i < sizeof(unsupported) / sizeof(*unsupported); ++i)
    {
        assert(Bounds_Execute(unsupported[i], 512) == SS_UNSUPPORTED);
    }
    for (size_t i = 0; i < sizeof(rejected) / sizeof(*rejected); ++i)
    {
        assert(Bounds_Execute(rejected[i], 512) == SS_INVALID);
    }
    assert(Bounds_Execute("watchdog status unknown", 16) == SS_INVALID);
    assert(Bounds_Execute("work status unknown", 16) == SS_INVALID);
    assert(Bounds_Execute("log status unknown", 16) == SS_INVALID);
    assert(Bounds_Execute("sensor scale -1", 64) == SS_INVALID);
    assert(Bounds_Execute("sensor scale 4294967296", 64) == SS_INVALID);
    assert(Bounds_Execute("sensor scale 4294967295", 64) == SS_OK && s_argument == UINT32_MAX);
    assert(Bounds_Execute("sensor status 1", 64) == SS_INVALID);
    assert(Bounds_Execute("sensor scale", 64) == SS_INVALID);
    assert(Bounds_Execute(" \tsensor\t  scale  008 ", 64) == SS_OK && s_argument == 8u);
    s_status = SS_WOULD_BLOCK;
    s_tick = UINT32_MAX - 2u;
    assert(Bounds_Execute("sensor status", 64) == SS_TIMEOUT && s_tick == 997u);
    s_status = SS_STALE;
    assert(Bounds_Execute("sensor status", 64) == SS_CANCELLED);
    s_status = SS_OK;
    char alias[64] = "fs cat board.txt";
    assert(ss_service_shell_execute(alias, alias, sizeof(alias)) == SS_OK);
    assert(strcmp(alias, "F407 reference HSI\n") == 0);
    uint8_t byte = 0;
    assert(ss_service_fs_read(NULL, 0, &byte, 1) == SS_INVALID);
    assert(ss_service_fs_read("board.txt", 0, NULL, 1) == SS_INVALID);
    assert(ss_service_fs_read("missing", 0, &byte, 1) == SS_EMPTY);
    assert(ss_service_fs_read("board.txt", UINT32_MAX, &byte, 1) == SS_OVERFLOW);
    assert(ss_service_fs_read("board.txt", 1, &byte, UINT32_MAX) == SS_OVERFLOW);
    assert(ss_service_fs_read("board.txt", 18, &byte, 0) == SS_OK);
    assert(ss_service_fs_read("board.txt", 18, &byte, 1) == SS_OVERFLOW && byte == 0);
    assert(ss_service_fs_read("board.txt", 17, &byte, 1) == SS_OK && byte == 'I');
}

int main(void)
{
    static const char *const commands[] = {
        "help", "sys info", "sys uptime", "app list", "app start sensor", "app stop sensor",
        "app pause sensor", "app resume sensor", "app restart sensor", "thread list", "thread stack",
        "thread budget", "device list", "comm list", "bus list", "bus status", "fault list",
        "fault show 7", "log level 5", "log show sensor", "trace start", "trace stop", "trace show",
        "log status console", "trace status", "work status sensor", "watchdog status sensor",
        "watchdog status", "fs ls", "fs cat welcome.txt", "sensor status", "sensor scale 4294967295"
    };
    Bounds_CheckInputs();
    for (size_t i = 0; i < sizeof(commands) / sizeof(*commands); ++i)
    {
        char expected[2048];
        assert(ss_service_shell_execute(commands[i], expected, sizeof(expected)) == SS_OK);
        const size_t length = strlen(expected);
        for (uint32_t cap = 0; cap <= length + 2u; ++cap)
        {
            const SsResult result = Bounds_Execute(commands[i], cap);
            assert(result == (cap == 0 ? SS_INVALID : (cap <= length ? SS_OVERFLOW : SS_OK)));
        }
        s_status = SS_DENIED;
        (void)Bounds_Execute(commands[i], 32u);
        s_status = SS_EMPTY;
        (void)Bounds_Execute(commands[i], 32u);
        s_status = SS_OK;
    }
    for (uint32_t n = 0; n < 100000u; ++n)
    {
        const size_t size = Bounds_NextWord() % 140u;
        char *line = malloc(size + 1u);
        assert(line);
        for (size_t i = 0; i < size; ++i)
        {
            const uint32_t word = Bounds_NextWord();
            line[i] = (char)((n & 1u) ? (32u + word % 95u) : (word & 255u));
        }
        line[size] = 0;
        (void)Bounds_Execute(line, Bounds_NextWord() % 401u);
        free(line);
    }
    return EXIT_SUCCESS;
}
