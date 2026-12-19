#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_service.h"
#include "ss_test.h"
#include "frame.h"

#if SS_SIMULATION
static void Monitor_CheckRecovery(uint32_t received)
{
    if (received < 3u)
    {
        ss_arch_simulation_end(4u);
    }
    SsFault fault;
    SsSample raw;
    SsSample output;
    SsRecord record;
    SsAppStatus sensor;
    if (ss_kernel_fault_read(0u, &fault) != SS_OK ||
        fault.app != SS_APP_RECORDER || fault.kind != 6u ||
        (fault.status & (1u << 16)) == 0u ||
        ss_service_log_read(SS_APP_RECORDER, 0u, &record) != SS_OK ||
        (record.code != 31u && record.code != 32u))
    {
        ss_arch_simulation_end(5u);
    }
    if (ss_app_port_read_try(SS_PORT_LATEST, &raw) != SS_OK || raw.generation != 1u ||
        ss_app_port_read_try(SS_PORT_OUTPUT, &output) != SS_OK ||
        output.value < 720u || output.value > 880u)
    {
        ss_arch_simulation_end(6u);
    }
    /* The system keeps controlling after the recorder fails. When the
     * sensor stops, the last filter output must age out as well. */
    if (ss_app_stop(SS_APP_SENSOR) != SS_OK ||
        ss_app_port_read_try(SS_PORT_LATEST, &raw) != SS_EMPTY ||
        ss_kernel_time_sleep(55u) != SS_OK ||
        ss_app_port_read_try(SS_PORT_OUTPUT, &output) != SS_OK || output.value != 0u)
    {
        ss_arch_simulation_end(7u);
    }
    if (ss_app_start(SS_APP_SENSOR) != SS_OK || ss_kernel_time_sleep(40u) != SS_OK ||
        ss_app_status(SS_APP_SENSOR, &sensor) != SS_OK || sensor.phase != SS_APP_RUNNING ||
        sensor.generation != 2u ||
        ss_app_port_read_try(SS_PORT_LATEST, &raw) != SS_OK || raw.generation != 2u ||
        ss_app_port_read_try(SS_PORT_OUTPUT, &output) != SS_OK ||
        output.value < 720u || output.value > 880u)
    {
        ss_arch_simulation_end(8u);
    }
    uint32_t expired;
    if (ss_service_watchdog_status(&expired) != SS_OK || expired != 0u)
    {
        ss_arch_simulation_end(9u);
    }
    ss_arch_simulation_end(0u);
}
#endif

void Monitor_Run(void)
{
    uint32_t knownFaults = 0u;
    uint32_t received = 0u;
    for (;;)
    {
        SsSample packet;
        if (ss_app_port_read_try(SS_PORT_FRAMES, &packet) == SS_OK)
        {
            const uint32_t cmd = (packet.value >> 8) & 65535u;
            if (cmd > 1000u || Frame_Encode(packet.value & 255u, cmd) != packet.value)
            {
                (void)ss_service_log_write(1u, 41u, packet.sequence);
#if SS_SIMULATION
                ss_arch_simulation_end(1u);
#endif
            }
            else
            {
                ++received;
                if ((received & 63u) == 0u)
                {
                    (void)ss_service_log_write(1u, 42u, received);
                }
            }
        }
        SsAppStatus recorder;
        if (ss_app_status(SS_APP_RECORDER, &recorder) == SS_OK &&
            recorder.faults != knownFaults)
        {
            knownFaults = recorder.faults;
            (void)ss_service_log_write(1u, 43u, knownFaults);
#if SS_SIMULATION
            if (recorder.phase != SS_APP_STOPPED || knownFaults != 1u)
            {
                ss_arch_simulation_end(2u);
            }
            Monitor_CheckRecovery(received);
#endif
        }
#if SS_SIMULATION
        if (ss_kernel_time_now() > 500u)
        {
            ss_arch_simulation_end(3u);
        }
#endif
        (void)ss_kernel_time_sleep(3u);
    }
}
