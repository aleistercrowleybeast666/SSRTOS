#include "ss_app.h"
#include "ss_config.h"
#include "ss_test.h"
#include "ss_kernel.h"
#include <stdatomic.h>

static atomic_uint s_cancelled;

static _Noreturn void Reader_RecordCancellation(uint32_t flag)
{
    (void)atomic_fetch_or_explicit(&s_cancelled, flag, memory_order_release);
    (void)ss_kernel_time_sleep(10000u);
    ss_arch_simulation_end(7u);
}

static _Noreturn void Reader_Run(SsId input, SsId reply, uint32_t flag)
{
    for (uint32_t round = 1u; ; ++round)
    {
        SsSample request;
        SsDelivery report;
        SsResult result = ss_app_port_wait(input, SS_CORE_FOREVER);
        if (round == 65u && result == SS_CANCELLED) { Reader_RecordCancellation(flag); }
        if (result != SS_OK ||
            ss_app_port_read_try(input, &request) != SS_OK ||
            request.sequence != round || request.value != round ||
            ss_app_port_write(reply, round, &report) != SS_OK)
        {
            ss_arch_simulation_end(4u);
        }
    }
}

void Reader_RunFirst(void)
{
    Reader_Run(SS_PORT_INPUTA, SS_PORT_ACKA, 1u);
}

void Reader_RunSecond(void)
{
    Reader_Run(SS_PORT_INPUTB, SS_PORT_ACKB, 2u);
}

void Reader_WaitUnrelated(void)
{
    if (ss_app_port_wait(SS_PORT_SPARE0, SS_CORE_FOREVER) != SS_CANCELLED)
    {
        ss_arch_simulation_end(5u);
    }
    Reader_RecordCancellation(4u);
}

void Reader_WaitSameRoute(void)
{
    if (ss_app_port_wait(SS_PORT_SPARE0, SS_CORE_FOREVER) != SS_CANCELLED)
    {
        ss_arch_simulation_end(8u);
    }
    Reader_RecordCancellation(8u);
}

void Supervisor_StopSender(void)
{
    SsAppStatus status;
    if (ss_app_stop(SS_APP_SENDER) != SS_OK ||
        ss_app_status(SS_APP_SENDER, &status) != SS_OK || status.phase != SS_APP_STOPPED ||
        atomic_load_explicit(&s_cancelled, memory_order_acquire) != 15u)
    {
        ss_arch_simulation_end(9u);
    }
    ss_arch_simulation_end(0u);
}
