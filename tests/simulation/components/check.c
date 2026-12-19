#include "ss_kernel.h"
#include "ss_app.h"
#include "ss_config.h"
#include "ss_probe.h"

static void Monitor_Expect(uint32_t generation)
{
    SsSample sample;
    if (ss_app_port_wait(SS_PORT_LOGGED, 100) != SS_OK ||
        ss_app_port_read_try(SS_PORT_LOGGED, &sample) != SS_OK || sample.value != 111)
    {
        Probe_Finish(1, "topic and rust consumer");
    }
    if (ss_app_port_read_try(SS_PORT_LATEST, &sample) != SS_OK ||
        sample.value != 12 || sample.generation != generation)
    {
        Probe_Finish(2, "state generation");
    }
}

void Monitor_Run(void)
{
    SsAppStatus status;
    SsSample old;
    Monitor_Expect(1);
    if (ss_app_pause(SS_APP_SENSOR) != SS_OK ||
        ss_app_status(SS_APP_SENSOR, &status) != SS_OK || status.phase != SS_APP_PAUSED ||
        ss_app_resume(SS_APP_SENSOR) != SS_OK || ss_app_restart(SS_APP_SENSOR) != SS_OK)
    {
        Probe_Finish(3, "pause resume restart");
    }
    if (ss_app_port_read_try(SS_PORT_LATEST, &old) != SS_EMPTY)
    {
        Probe_Finish(4, "output not invalidated");
    }
    Monitor_Expect(2);
    if (ss_app_stop(SS_APP_SENSOR) != SS_OK || ss_app_status(SS_APP_SENSOR, &status) != SS_OK ||
        status.phase != SS_APP_STOPPED || ss_app_start(SS_APP_SENSOR) != SS_OK)
    {
        Probe_Finish(5, "stop start");
    }
    Monitor_Expect(3);
    if (ss_app_pause(0) != SS_DENIED)
    {
        Probe_Finish(6, "control permission");
    }
    Probe_Finish(0, "ports state queue bus lifecycle private data mixed");
}
