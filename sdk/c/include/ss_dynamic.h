#ifndef __SS_DYNAMIC_H
#define __SS_DYNAMIC_H

#include "ss_core.h"

typedef uint32_t SsTicket;
typedef struct
{
    SsTicket ticket;
    uint32_t address;
} SsAllocation;

typedef enum
{
    SS_OBJECT_SEMAPHORE = 1,
    SS_OBJECT_MUTEX = 2,
    SS_OBJECT_QUEUE = 3,
    SS_OBJECT_TIMER = 4
} SsObjectKind;

#define SS_COMM_GIVE 1u
#define SS_COMM_TAKE 2u
#define SS_COMM_LOCK 1u
#define SS_COMM_UNLOCK 2u
#define SS_COMM_REPAIR 3u
#define SS_COMM_SEND 1u
#define SS_COMM_RECEIVE 2u
#define SS_COMM_TIMER_ARM 1u
#define SS_COMM_TIMER_POLL 2u
#define SS_COMM_TIMER_CANCEL 3u
#define SS_COMM_TIMER_PERIODIC 4u
#define SS_COMM_DYNAMIC_QUEUE_CAPACITY 8u

#ifdef __cplusplus
extern "C" {
#endif
SsResult ss_app_heap_allocate(uint32_t bytes, SsAllocation *allocation);
SsResult ss_app_heap_free(SsTicket ticket);
SsResult ss_kernel_thread_create(SsId entry, uint32_t priority, SsTicket *ticket);
SsResult ss_kernel_thread_destroy(SsTicket ticket);
SsResult ss_comm_object_create(SsObjectKind kind, uint32_t parameter, SsTicket *ticket);
SsResult ss_comm_object_destroy(SsTicket ticket);
SsResult ss_comm_object_apply_try(SsTicket ticket, uint32_t operation, uint32_t argument, uint32_t *result);
#ifdef __cplusplus
}
#endif
#endif
