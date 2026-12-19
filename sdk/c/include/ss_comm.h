#ifndef __SS_COMM_H
#define __SS_COMM_H

#include "ss_core.h"

#ifdef __cplusplus
extern "C" {
#endif

SsResult ss_comm_notify_send(SsId target, uint32_t bits);
SsResult ss_comm_notify_wait(SsTick timeout);
uint32_t ss_comm_notify_take_try(void);

#ifdef __cplusplus
}
#endif
#endif
