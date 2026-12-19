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

/* 1..256 bytes per call. Keep the payload and separate count on the calling
 * thread's active stack. A stream transfer can be partial. Framed messages
 * use two length bytes and stay queued on SS_OVERFLOW (*used = needed). */
#define SS_COMM_MAX_BYTES 256u
SsResult ss_comm_stream_write_try(SsId object, const uint8_t *data, uint32_t len, uint32_t *used);
SsResult ss_comm_stream_read_try(SsId object, uint8_t *data, uint32_t len, uint32_t *used);
SsResult ss_comm_message_send_try(SsId object, const uint8_t *data, uint32_t len);
SsResult ss_comm_message_receive_try(SsId object, uint8_t *data, uint32_t len, uint32_t *used);

/* Non-consuming snapshot. Bit i means members[i] was readable when woken.
 * Recheck the object on use. Another thread may already have consumed it. */
SsResult ss_comm_waitset_wait(SsId object, uint32_t *ready, SsTick timeout);

#ifdef __cplusplus
}
#endif
#endif
