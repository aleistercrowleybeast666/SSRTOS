#ifndef __CONTROLLER_H
#define __CONTROLLER_H

#include "ss_app.h"
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "board_ids.h"

enum
{
    Test_CanId = 0x123u,
    Test_Frame = 40u,
    Test_Limit = 60000u,
    Test_Period = 500u,
    Test_Pulse = 125u,
    Test_Payload = 0x43000000u
};

static inline uint32_t Test_Round(void)
{
    return 1u + ss_kernel_time_now() / Test_Frame;
}

#endif
