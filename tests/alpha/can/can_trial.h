#ifndef __CAN_TRIAL_H
#define __CAN_TRIAL_H

#include "ss_config.h"
#include "ss_app.h"
#include "ss_kernel.h"
#include "ss_driver.h"

#define CAN_ROUNDS 2048u
#define CAN_PRESSURE 32u
#define CAN_PROBE 0x13572468u
#define CAN_READY 0x43211234u
#define CAN_LOAD 0x7af00fabu
#define CAN_ACK 0x6af00fabu
#define CAN_DRAIN 0x55990000u
#define CAN_BURST 0x99000000u

typedef struct
{
    uint32_t magic, role, failure, rounds, digest_one, digest_two, offline, pressure;
    uint32_t accepted, blocked, denied, generation, started, transfer, ended, commit;
} CanReport;

_Static_assert(sizeof(CanReport) == 64u, "CAN trial report");

#endif
