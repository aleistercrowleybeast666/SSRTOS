#ifndef __SS_COMM_H
#define __SS_COMM_H

#include "ss_core.h"

#ifdef __cplusplus
extern "C" {
#endif

SsResult ss_comm_notify_send(SsId target, uint32_t bits);
SsResult ss_comm_notify_wait(SsTick timeout);
uint32_t ss_comm_notify_take_try(void);

#define SS_COMM_EVENT_ANY 0u
#define SS_COMM_EVENT_ALL 1u
#define SS_COMM_EVENT_CONSUME 2u

SsResult ss_comm_semaphore_take(SsId object, SsTick timeout);
SsResult ss_comm_semaphore_give(SsId object);
SsResult ss_comm_mutex_lock(SsId object, SsTick timeout);
SsResult ss_comm_mutex_unlock(SsId object);
SsResult ss_comm_mutex_repair(SsId object);
SsResult ss_comm_queue_send(SsId object, uint32_t value, SsTick timeout);
SsResult ss_comm_queue_receive(SsId object, uint32_t *value, SsTick timeout);
SsResult ss_comm_event_post(SsId object, uint32_t bits);
SsResult ss_comm_event_wait(SsId object, uint32_t mask, uint32_t options, SsTick timeout);
SsResult ss_comm_event_clear(SsId object, uint32_t bits);

#ifdef __cplusplus
}
#endif
#endif
