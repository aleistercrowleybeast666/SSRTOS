#ifndef __SS_APP_H
#define __SS_APP_H
#include "ss_core.h"

typedef struct
{
    uint32_t delivered;
    uint32_t failed;
    SsResult first_error;
} SsDelivery;

typedef struct
{
    uint32_t value;
    uint32_t sequence;
    uint32_t tick_low;
    uint32_t tick_high;
    uint32_t generation;
} SsSample;

typedef enum
{
    SS_APP_STOPPED,
    SS_APP_STARTING,
    SS_APP_RUNNING,
    SS_APP_PAUSED,
    SS_APP_STOPPING,
    SS_APP_FAULTED
} SsAppPhase;

typedef struct
{
    SsAppPhase phase;
    uint32_t generation;
    uint32_t faults;
} SsAppStatus;

#ifdef __cplusplus
extern "C" {
#endif
SsResult ss_app_port_write(SsId port, uint32_t value, SsDelivery *report);
SsResult ss_app_port_read_try(SsId port, SsSample *value);
SsResult ss_app_port_wait(SsId port, SsTick timeout);
SsResult ss_app_port_reply(SsId port, uint32_t sequence, uint32_t value);
SsResult ss_app_port_collect_try(SsId port, SsSample *reply);
SsResult ss_app_start(SsId app);
SsResult ss_app_stop(SsId app);
SsResult ss_app_pause(SsId app);
SsResult ss_app_resume(SsId app);
SsResult ss_app_restart(SsId app);
SsResult ss_app_status(SsId app, SsAppStatus *status);
#ifdef __cplusplus
}
#endif
#endif
