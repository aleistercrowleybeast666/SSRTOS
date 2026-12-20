/* Scripted console on the ordinary application API. The board needs no UART,
 * GPIO, external file system, or debugger while the checks are running. */
#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_service.h"
#include "ss_test.h"

typedef struct
{
    uint32_t magic;
    uint32_t failure;
    uint32_t commands;
    uint32_t overwritten;
    uint32_t releases;
    uint32_t alarm;
    uint32_t generation;
    uint32_t stackPeak;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t published;
    uint32_t consumed;
    uint32_t switches;
    uint32_t commit;
} ServicesReport;

static volatile ServicesReport s_service_report;

static _Noreturn void Console_Fail(uint32_t code)
{
    s_service_report.failure = code;
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    for (;;)
    {
        (void)ss_kernel_time_sleep(1000u);
    }
#endif
}

static void Console_Wait(SsTick delay)
{
    if (ss_kernel_time_sleep(delay) != SS_OK)
    {
        Console_Fail(1u);
    }
}

static void Console_Expect(const char *line, SsResult expected, const char *part, uint32_t code)
{
    char text[1024];
    if (ss_service_shell_execute(line, text, sizeof(text)) != expected)
    {
        Console_Fail(code);
    }
    ++s_service_report.commands;
    if (!part[0])
    {
        return;
    }
    for (uint32_t i = 0u; i < sizeof(text) && text[i]; ++i)
    {
        uint32_t j = 0u;
        while (part[j] && i + j < sizeof(text) && part[j] == text[i + j])
        {
            ++j;
        }
        if (!part[j])
        {
            return;
        }
    }
    Console_Fail(code + 100u);
}

static void Console_CheckInventory(void)
{
    Console_Expect("help", SS_OK, "sensor scale <u32>", 2u);
    Console_Expect("sys info", SS_OK, "Standard", 3u);
    Console_Expect("sys uptime", SS_OK, "ticks=", 4u);
    Console_Expect("thread list", SS_OK, "Console_Run Running", 5u);
    Console_Expect("thread stack", SS_OK, "sampled_peak=", 6u);
    Console_Expect("thread budget", SS_OK, "Sensor_Run thread=", 7u);
    Console_Expect("comm list", SS_OK, "sensor.changed Event", 8u);
    Console_Expect("device list", SS_OK, "none", 9u);
    Console_Expect("fault list", SS_OK, "none", 10u);
    Console_Expect("fault show 0", SS_EMPTY, "", 11u);
    Console_Expect("bus list", SS_OK, "@sample <- sensor.sample", 12u);
    Console_Expect("bus status", SS_OK, "sent=", 13u);
    Console_Expect("fs ls", SS_OK, "units.txt", 14u);
    Console_Expect("fs cat welcome.txt", SS_OK, "SSRTOS services", 15u);
    Console_Expect("fs cat ../file", SS_EMPTY, "", 16u);
    uint8_t data[2] = {0};
    char shortened[4];
    if (ss_service_fs_read("units.txt", 5u, data, sizeof(data)) != SS_OK ||
        data[0] != 'm' || data[1] != 's' ||
        ss_service_fs_read("units.txt", 6u, data, sizeof(data)) != SS_OVERFLOW ||
        ss_service_fs_read("units.txt", UINT32_MAX, data, sizeof(data)) != SS_OVERFLOW ||
        data[0] != 'm' || data[1] != 's' ||
        ss_service_shell_execute("help", shortened, sizeof(shortened)) != SS_OVERFLOW ||
        shortened[3] != 0)
    {
        Console_Fail(17u);
    }
}

static void Console_CheckWork(void)
{
    SsWork work;
    if (ss_service_work_take_try(&work) != SS_EMPTY ||
        ss_service_work_submit(1u, 1u, 0u, 1u) != SS_INVALID ||
        ss_service_work_submit(1u, 0u, 0u, 5u) != SS_OK ||
        ss_service_work_submit(1u, 0u, 0u, 0u) != SS_BUSY ||
        ss_service_work_submit(2u, 0u, 0u, 0u) != SS_OK ||
        ss_service_work_submit(3u, 900u, 0u, 0u) != SS_OK ||
        ss_service_work_submit(4u, 0u, 0u, 8u) != SS_OK ||
        ss_service_work_submit(5u, 0u, 0u, 0u) != SS_FULL ||
        ss_service_work_signal(3u) != SS_OK || ss_service_work_signal(4u) != SS_OK)
    {
        Console_Fail(18u);
    }
    Console_Expect("work status console", SS_OK, "capacity=4 used=4 ready=2 periodic=0 events=2", 19u);
    if (ss_service_work_take_try(&work) != SS_OK || work.key != 1u || work.events != 5u ||
        ss_service_work_take_try(&work) != SS_OK || work.key != 2u || work.events != 0u ||
        ss_service_work_take_try(&work) != SS_EMPTY ||
        ss_service_work_cancel(1u) != SS_OK || ss_service_work_cancel(3u) != SS_OK ||
        ss_service_work_cancel(3u) != SS_EMPTY || ss_service_work_cancel(4u) != SS_OK ||
        ss_service_work_submit(5u, 10u, 0u, 0u) != SS_OK ||
        ss_service_work_take_try(&work) != SS_EMPTY)
    {
        Console_Fail(20u);
    }
    Console_Wait(12u);
    if (ss_service_work_take_try(&work) != SS_OK || work.key != 5u || work.releases != 1u ||
        ss_service_work_take_try(&work) != SS_EMPTY ||
        ss_service_work_submit(6u, 0u, 4u, 0u) != SS_OK)
    {
        Console_Fail(21u);
    }
    Console_Wait(14u);
    if (ss_service_work_take_try(&work) != SS_OK || work.key != 6u || work.releases < 4u ||
        ss_service_work_cancel(6u) != SS_OK)
    {
        Console_Fail(22u);
    }
    s_service_report.releases = work.releases;
    if (ss_service_work_take_try(&work) != SS_EMPTY)
    {
        Console_Fail(70u);
    }
    Console_Expect("work status sensor", SS_OK, "periodic=1 events=1", 23u);
}

static void Console_CheckJournals(void)
{
    SsRecord record;
    Console_Expect("log level 6", SS_INVALID, "", 24u);
    Console_Expect("log level 2", SS_OK, "", 25u);
    if (ss_service_log_write(3u, 99u, 10u) != SS_OK ||
        ss_service_log_read(0u, 0u, &record) != SS_EMPTY)
    {
        Console_Fail(26u);
    }
    for (uint32_t i = 0u; i < 10u; ++i)
    {
        if (ss_service_log_write(2u, i, 100u + i) != SS_OK)
        {
            Console_Fail(27u);
        }
    }
    if (ss_service_log_read(0u, 0u, &record) != SS_OK || record.code != 9u ||
        record.value != 109u || record.overwritten != 2u ||
        ss_service_log_read(0u, 7u, &record) != SS_OK || record.code != 2u)
    {
        Console_Fail(28u);
    }
    s_service_report.overwritten = record.overwritten;
    if (ss_service_log_read(0u, 8u, &record) != SS_EMPTY)
    {
        Console_Fail(71u);
    }
    Console_Expect("log status console", SS_OK, "retained=8 overwritten=2 level=2", 29u);
    Console_Expect("log show console", SS_OK, "code=9 value=109", 30u);
    Console_Expect("trace start", SS_OK, "", 31u);
    Console_Wait(8u);
    Console_Expect("trace stop", SS_OK, "", 32u);
    Console_Expect("trace show", SS_OK, "code=1", 33u);
    Console_Expect("trace status", SS_OK, "enabled=0", 34u);
    SsRecord last;
    if (ss_service_trace_read(0u, &last) != SS_OK)
    {
        Console_Fail(35u);
    }
    Console_Wait(8u);
    if (ss_service_trace_read(0u, &record) != SS_OK || record.tick != last.tick ||
        record.source != last.source || record.value != last.value || record.overwritten != last.overwritten)
    {
        Console_Fail(36u);
    }
}

static void Console_CheckCommands(void)
{
    SsSnapshot view;
    uint32_t value = UINT32_MAX;
    if (ss_service_parameter_get(0u, &value) != SS_DENIED || value != UINT32_MAX ||
        ss_service_parameter_set(0u, 3u) != SS_DENIED ||
        ss_service_shell_query(SS_QUERY_WORK, 2u, &view) != SS_INVALID ||
        ss_service_shell_query(SS_QUERY_LOG, UINT32_MAX, &view) != SS_INVALID ||
        ss_service_shell_query(SS_QUERY_TRACE, 1u, &view) != SS_INVALID ||
        ss_service_shell_query(SS_QUERY_WATCHDOG, 2u, &view) != SS_INVALID ||
        ss_service_watchdog_feed() != SS_DENIED)
    {
        Console_Fail(37u);
    }
    Console_Expect("app stop console", SS_DENIED, "", 38u);
    Console_Expect("sensor status", SS_OK, "value=2", 39u);
    Console_Expect("sensor scale 8", SS_OK, "value=8", 40u);
    Console_Expect("sensor scale 20", SS_INVALID, "", 41u);
    Console_Expect("sensor scale 0x20", SS_INVALID, "", 42u);
    Console_Expect("sensor scale 4294967296", SS_INVALID, "", 43u);
    Console_Expect("sensor status", SS_OK, "value=8", 44u);
    Console_Wait(12u);
    Console_Expect("log show sensor", SS_OK, "code=2 value=8", 45u);
    SsSample sample;
    if (ss_app_port_read_try(SS_PORT_LATEST, &sample) != SS_OK || (sample.value & 255u) != 8u)
    {
        Console_Fail(46u);
    }
}

static void Console_CheckWatchdog(void)
{
    SsSnapshot before, after;
    Console_Expect("app pause sensor", SS_OK, "accepted", 47u);
    Console_Expect("sensor status", SS_STATE, "", 48u);
    if (ss_service_shell_query(SS_QUERY_WATCHDOG, SS_PEER_SENSOR, &before) != SS_OK ||
        before.fields[0] != 1u || before.fields[1] != 80u || before.fields[2] == 0u)
    {
        Console_Fail(49u);
    }
    Console_Wait(90u);
    if (ss_service_shell_query(SS_QUERY_WATCHDOG, SS_PEER_SENSOR, &after) != SS_OK ||
        after.fields[2] != before.fields[2] || after.fields[3] != 0u)
    {
        Console_Fail(50u);
    }
    Console_Expect("app resume sensor", SS_OK, "accepted", 51u);
    Console_Expect("sensor stall", SS_OK, "value=1", 52u);
    Console_Wait(90u);
    Console_Expect("watchdog status", SS_OK, "expired_mask=2", 53u);
    Console_Expect("watchdog status sensor", SS_OK, "remaining=0 expired=1", 54u);
    Console_Expect("sensor feed", SS_EXPIRED, "", 55u);
    SsRecord alarm;
    uint32_t mask;
    if (ss_service_watchdog_status(&mask) != SS_OK || mask != (1u << SS_PEER_SENSOR) ||
        ss_service_log_read(SS_PEER_SENSOR, 0u, &alarm) != SS_OK ||
        alarm.code != UINT32_C(0xffff0001) || alarm.source != SS_PEER_SENSOR || alarm.value != 80u)
    {
        Console_Fail(56u);
    }
    s_service_report.alarm = mask;
}

static void Console_CheckRecovery(void)
{
    SsAppStatus before, after;
    SsResponse reply;
    uint32_t ticket, second;
    if (ss_app_status(SS_PEER_SENSOR, &before) != SS_OK ||
        ss_service_command_submit_try(0u, 0u, &ticket) != SS_OK ||
        ss_service_command_submit_try(0u, 0u, &second) != SS_BUSY)
    {
        Console_Fail(57u);
    }
    Console_Expect("app restart sensor", SS_OK, "accepted", 58u);
    if (ss_service_command_collect_try(ticket, &reply) != SS_STALE)
    {
        Console_Fail(59u);
    }
    Console_Expect("watchdog status", SS_OK, "expired_mask=0", 60u);
    Console_Expect("sensor status", SS_OK, "value=2", 61u);
    Console_Expect("app stop sensor", SS_OK, "accepted", 62u);
    Console_Expect("app list", SS_OK, "sensor Stopped", 63u);
    Console_Expect("work status sensor", SS_OK, "used=0", 64u);
    Console_Expect("sensor status", SS_STATE, "", 65u);
    Console_Expect("app start sensor", SS_OK, "accepted", 66u);
    Console_Expect("sensor status", SS_OK, "value=2", 67u);
    if (ss_app_status(SS_PEER_SENSOR, &after) != SS_OK || after.phase != SS_APP_RUNNING ||
        after.generation != before.generation + 2u || after.faults != 0u)
    {
        Console_Fail(68u);
    }
    s_service_report.generation = after.generation;
}

static void Console_Monitor(void)
{
    uint32_t previous = 0u;
    for (uint32_t round = 1u; ; ++round)
    {
        Console_Wait(20u);
        SsSample sample;
        SsSnapshot bus, thread;
        uint32_t mask;
        if (ss_app_port_read_try(SS_PORT_LATEST, &sample) != SS_OK ||
            (sample.value & 255u) != 2u || sample.sequence == previous ||
            sample.generation != s_service_report.generation ||
            ss_service_watchdog_status(&mask) != SS_OK || mask != 0u ||
            ss_service_shell_query(SS_QUERY_BUS, 0u, &bus) != SS_OK ||
            ss_service_shell_query(SS_QUERY_THREAD, 0u, &thread) != SS_OK ||
            thread.fields[4] == 0u || thread.fields[4] >= thread.fields[3] ||
            bus.fields[1] != round + 1u || bus.fields[3] < 2u)
        {
            Console_Fail(69u);
        }
        previous = sample.sequence;
        s_service_report.rounds = round;
        s_service_report.stackPeak = thread.fields[4];
        s_service_report.ticks = ss_kernel_time_now();
        s_service_report.published = bus.fields[0];
        s_service_report.consumed = bus.fields[1];
        s_service_report.switches = thread.fields[5];
        __asm__ volatile("dmb" ::: "memory");
        s_service_report.commit = round;
#if SS_SIMULATION
        if (round == 8u)
        {
            ss_arch_simulation_end(0u);
        }
#endif
    }
}

void Console_Run(void)
{
    s_service_report.magic = UINT32_C(0x53535631);
    Console_CheckInventory();
    Console_CheckWork();
    Console_CheckJournals();
    Console_CheckCommands();
    Console_CheckWatchdog();
    Console_CheckRecovery();
    Console_Monitor();
}
