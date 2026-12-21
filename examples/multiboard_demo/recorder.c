#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_test.h"

static _Noreturn void Recorder_Fail(uint32_t reason)
{
#if SS_SIMULATION
    ss_arch_simulation_end(reason);
#else
    (void)reason;
    for (;;) { (void)ss_kernel_job_complete(); }
#endif
}

static void Recorder_Consume(SsDiagnosticLane lane, uint32_t round)
{
    SsDiagnosticRecord record;
    SsRecordInfo info;
    if (ss_service_diagnostics_take_try(lane, &record, &info) != SS_DIAGNOSTIC_OK ||
        record.sequence != round || record.code != round ||
        info.sequence != round || info.generation != 1u)
    {
        Recorder_Fail(7u);
    }
    switch (lane.kind)
    {
        case SS_DIAGNOSTIC_LOG:
            if (record.length != 2u || record.data[0] != 'o' || record.data[1] != 'k') { Recorder_Fail(8u); }
            break;
        case SS_DIAGNOSTIC_BINARY:
            if (record.length != 4u || record.data[0] != 0u || record.data[1] != 255u ||
                record.data[2] != (uint8_t)round || record.data[3] != (uint8_t)~round)
            {
                Recorder_Fail(9u);
            }
            break;
        case SS_DIAGNOSTIC_FAULT:
            if (record.length != 0u) { Recorder_Fail(10u); }
            break;
        default: Recorder_Fail(11u);
    }
}

void Recorder_Run(void)
{
    const SsDiagnosticLane log = SS_DIAGNOSTIC_IN_LOG_INIT;
    const SsDiagnosticLane data = SS_DIAGNOSTIC_IN_DATA_INIT;
    const SsDiagnosticLane fault = SS_DIAGNOSTIC_IN_FAULT_INIT;
    uint8_t store[8] = {0};
    const SsStorageFile files[] = {{.ram = store, .size = sizeof(store)}};
    SsStorageVolume volume = {.files = files, .count = 1u};
    SsStorageServer server = {.link = SS_STORAGE_SERVER_SAMPLER_INIT};
    if (ss_kernel_job_complete() != SS_OK) { Recorder_Fail(12u); }
    for (uint32_t round = 1u; ; ++round)
    {
        Recorder_Consume(log, round);
        Recorder_Consume(data, round);
        Recorder_Consume(fault, round);
        if (ss_service_storage_serve_try(&server, ss_service_storage_memory, &volume) != SS_STORAGE_OK ||
            ss_kernel_job_complete() != SS_OK)
        {
            Recorder_Fail(13u);
        }
    }
}
