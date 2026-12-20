#ifndef __SS_SERVICE_H
#define __SS_SERVICE_H

#include "ss_core.h"

typedef struct
{
    uint32_t key;
    uint32_t releases;
    uint32_t events;
} SsWork;

typedef struct
{
    uint32_t ticket;
    uint32_t command;
    uint32_t argument;
} SsCommand;

typedef struct
{
    SsResult status;
    uint32_t value;
} SsResponse;

typedef struct
{
    uint32_t tick;
    uint32_t source;
    uint32_t level;
    uint32_t code;
    uint32_t value;
    uint32_t overwritten;
} SsRecord;

typedef struct
{
    uint32_t fields[8];
} SsSnapshot;

typedef enum
{
    SS_QUERY_APP,
    SS_QUERY_THREAD,
    SS_QUERY_BUDGET,
    SS_QUERY_BUS,
    SS_QUERY_TIME,
    /* Per-app fields: capacity, used, ready, periodic, event-triggered. */
    SS_QUERY_WORK,
    /* Per-app log / global trace (index 0): capacity, retained, lost, level. */
    SS_QUERY_LOG,
    SS_QUERY_TRACE,
    /* Per-app fields: monitored, period, remaining, expired. */
    SS_QUERY_WATCHDOG
} SsQuery;

typedef enum
{
    SS_CONTROL_START,
    SS_CONTROL_STOP,
    SS_CONTROL_PAUSE,
    SS_CONTROL_RESUME,
    SS_CONTROL_RESTART
} SsControl;

#ifdef __cplusplus
extern "C" {
#endif
/* Only the configured console can publish. No I/O or debugger is required. */
SsResult ss_service_debug_publish(void);
SsResult ss_service_shell_execute(const char *line, char *out, uint32_t capacity);
SsResult ss_service_shell_query(SsQuery kind, uint32_t index, SsSnapshot *out);
SsResult ss_service_shell_control(SsId target, SsControl control);
SsResult ss_service_log_write(uint32_t level, uint32_t code, uint32_t value);
SsResult ss_service_log_level_set(uint32_t level);
SsResult ss_service_log_read(SsId app, uint32_t age, SsRecord *out);
SsResult ss_service_trace_enable(uint32_t enabled);
SsResult ss_service_trace_read(uint32_t age, SsRecord *out);
SsResult ss_service_watchdog_feed(void);
SsResult ss_service_watchdog_status(uint32_t *mask);
SsResult ss_service_work_submit(uint32_t key, SsTick delay, SsTick period, uint32_t filter);
SsResult ss_service_work_signal(uint32_t events);
SsResult ss_service_work_cancel(uint32_t key);
SsResult ss_service_work_take_try(SsWork *work);
SsResult ss_service_parameter_get(SsId id, uint32_t *value);
SsResult ss_service_parameter_set(SsId id, uint32_t value);
SsResult ss_service_command_submit_try(SsId id, uint32_t argument, uint32_t *ticket);
SsResult ss_service_command_take_try(SsCommand *command);
SsResult ss_service_command_reply(uint32_t ticket, SsResult status, uint32_t value);
SsResult ss_service_command_collect_try(uint32_t ticket, SsResponse *response);
SsResult ss_service_fs_read(const char *name, uint32_t offset, uint8_t *out, uint32_t size);
#ifdef __cplusplus
}
static_assert(sizeof(SsCommand) == 12 && sizeof(SsRecord) == 24, "SS service ABI");
#else
_Static_assert(sizeof(SsCommand) == 12 && sizeof(SsRecord) == 24, "SS service ABI");
#endif
#endif
