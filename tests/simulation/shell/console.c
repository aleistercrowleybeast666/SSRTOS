#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_app.h"
#include "ss_service.h"

_Noreturn void ss_arch_simulation_end(uint32_t result);

static void Probe_Check(const char *line, SsResult expected, const char *part, uint32_t code)
{
    char text[1024];
    const SsResult result = ss_service_shell_execute(line, text, sizeof(text));
    if (expected != result)
    {
        ss_arch_simulation_end(code);
    }
    if (!part[0])
    {
        return;
    }
    for (uint32_t i = 0; text[i]; ++i)
    {
        uint32_t j = 0;
        while (part[j] && part[j] == text[i+j])
        {
            ++j;
        }
        if (!part[j])
        {
            return;
        }
    }
    ss_arch_simulation_end(code + 50u);
}

void Console_Run(void)
{
    uint32_t value;
    uint8_t data[4];
    if (ss_service_parameter_get(0u, &value) != SS_DENIED ||
        ss_service_shell_query(SS_QUERY_APP, 0u, (SsSnapshot *)0x20000000u) != SS_DENIED ||
        ss_app_start(SS_APP_DEFECT) != SS_DENIED ||
        ss_service_fs_read("board.txt", UINT32_MAX, data, sizeof(data)) != SS_OVERFLOW ||
        ss_service_fs_read("board.txt", 0u, data, sizeof(data)) != SS_OK || data[0] != 'F')
    {
        ss_arch_simulation_end(10);
    }
    Probe_Check("fault list", SS_OK, "kind=4", 11);
    Probe_Check("fault show 0", SS_OK, "app=2", 12);
    Probe_Check("app start defect", SS_DENIED, "", 13);
    Probe_Check("sensor status", SS_OK, "value=2", 14);
    Probe_Check("sensor scale 8", SS_OK, "value=8", 15);
    Probe_Check("sensor status", SS_OK, "value=8", 16);
    Probe_Check("sensor scale 20", SS_INVALID, "", 17);
    Probe_Check("sensor scale 0x20", SS_INVALID, "", 18);
    Probe_Check("thread budget", SS_OK, "Sensor_Run thread=", 19);
    Probe_Check("app pause sensor", SS_OK, "accepted", 20);
    Probe_Check("sensor status", SS_STATE, "", 21);
    Probe_Check("app resume sensor", SS_OK, "accepted", 22);
    Probe_Check("app stop sensor", SS_OK, "accepted", 23);
    Probe_Check("app list", SS_OK, "sensor Stopped", 24);
    Probe_Check("app start sensor", SS_OK, "accepted", 25);
    Probe_Check("sensor status", SS_OK, "value=2", 26);
    Probe_Check("watchdog status", SS_OK, "expired_mask=0", 27);
    Probe_Check("work status sensor", SS_OK, "periodic=1 events=1", 28);
    Probe_Check("log status console", SS_OK, "capacity=8", 29);
    Probe_Check("watchdog status sensor", SS_OK, "monitored=1 period=500", 30);
    Probe_Check("trace status", SS_OK, "enabled=0", 31);
    ss_arch_simulation_end(0);
}
