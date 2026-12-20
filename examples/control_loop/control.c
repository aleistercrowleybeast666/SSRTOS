/* Integer PI controller. Only a State port receives the output. */
#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_service.h"
#include "ss_test.h"

typedef struct
{
    uint32_t round;
    uint32_t measured;
    uint32_t command;
    uint32_t integral;
    uint32_t checksum;
    uint32_t limited;
    uint32_t sample_tick;
    uint32_t commit;
} ControlReport;

/* The debugger can always inspect the preceding completed record. */
static volatile ControlReport s_control_report[2];
static volatile uint32_t s_control_failure;

static _Noreturn void Control_Fail(uint32_t reason)
{
    s_control_failure = reason;
#if SS_SIMULATION
    ss_arch_simulation_end(reason);
#else
    for (;;) { (void)ss_kernel_time_sleep(1000u); }
#endif
}

static int32_t Control_Clamp(int32_t value, int32_t maximum)
{
    if (value < 0) { return 0; }
    return value > maximum ? maximum : value;
}

void Control_Run(void)
{
    int32_t integral = 0;
    uint32_t checksum = 0u;
    uint32_t limited = 0u;
    for (uint32_t round = 1u; ; ++round)
    {
        SsSample sample;
        SsResult result = ss_app_port_read_try(SS_PORT_FEEDBACK, &sample);
        if (result != SS_OK) { Control_Fail(200u + (uint32_t)result); }
        if (sample.sequence != round) { Control_Fail(21u); }
        if (sample.generation != 1u || sample.value > 4095u) { Control_Fail(26u); }
        if (sample.tick_low != 2u * (round - 1u)) { Control_Fail(27u); }
        const int32_t target = ((round - 1u) & 32u) != 0u ? 1024 : 3072;
        const int32_t error = target - (int32_t)sample.value;
        integral = Control_Clamp(integral + error, 4095 * 8);
        const int32_t demand = 2 * error + integral / 8;
        const uint32_t command = (uint32_t)Control_Clamp(demand, 4095);
        if ((int32_t)command != demand) { ++limited; }
        SsDelivery report;
        if (ss_app_port_write(SS_PORT_COMMAND, command, &report) != SS_OK ||
            report.failed != 0u || report.delivered != 2u)
        {
            Control_Fail(22u);
        }
        if (ss_service_watchdog_feed() != SS_OK) { Control_Fail(23u); }
        checksum += sample.value + (command << 12);
        volatile ControlReport *record = &s_control_report[round & 1u];
        record->round = round;
        record->measured = sample.value;
        record->command = command;
        record->integral = (uint32_t)integral;
        record->checksum = checksum;
        record->limited = limited;
        record->sample_tick = sample.tick_low;
        __asm__ volatile("dmb" ::: "memory");
        record->commit = round;
#if SS_SIMULATION
        if (round == 128u)
        {
            if (sample.value != 1119u || command != 1084u || integral != 10198 ||
                checksum != 1068451882u || limited != 14u)
            {
                Control_Fail(24u);
            }
            ss_arch_simulation_end(0u);
        }
#endif
        if (ss_kernel_job_complete() != SS_OK) { Control_Fail(25u); }
    }
}
