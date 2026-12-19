#include "servo.h"
#include "ss_kernel.h"
#include "ss_test.h"

/* Pure calibration function called from the Rust controller. */
int32_t Servo_ClampCommand(int32_t value)
{
    if (value < -1000)
    {
        return -1000;
    }
    return value > 1000 ? 1000 : value;
}

void Servo_Run(void)
{
    static const int32_t vectors[][3] = {
        {320, 300, 60}, {50, 51, -3}, {100, 100, 0},
        {INT32_MIN, INT32_MAX, -1000}, {INT32_MAX, INT32_MIN, 1000}
    };
    for (;;)
    {
        uint32_t status = 0u;
        for (uint32_t i = 0; i < sizeof(vectors) / sizeof(vectors[0]); ++i)
        {
            int32_t output = Control_ComputeOutput(vectors[i][0], vectors[i][1]);
            if (output != vectors[i][2] || ss_kernel_time_sleep(1u) != SS_OK)
            {
                status = i + 1u;
                break;
            }
        }
#if SS_SIMULATION
        ss_arch_simulation_end(status);
#else
        (void)ss_kernel_time_sleep(status == 0u ? 100u : 1000u);
#endif
    }
}
