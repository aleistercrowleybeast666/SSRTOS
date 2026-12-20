/* Runs in the console application. No privileged formatter, eval or dynamic
 * registration. All command names and file data are generated at build time. */
#include "ss_service.h"
#include "ss_kernel.h"
#include "ss_app.h"
#include "ss_protection.h"
#include "ss_shell_config.h"

typedef struct
{
    char *out;
    uint32_t capacity;
    uint32_t used;
    SsResult status;
} ShellWriter;

typedef struct
{
    char line[112];
    const char *word[3];
    uint32_t count;
} ShellInput;

static int Shell_Equals(const char *left, const char *right)
{
    while (*left && *left == *right)
    {
        ++left;
        ++right;
    }
    return *left == *right;
}

static void Shell_Put(ShellWriter *writer, char c)
{
    if (writer->used + 1u >= writer->capacity)
    {
        writer->status = SS_OVERFLOW;
        return;
    }
    writer->out[writer->used++] = c;
    writer->out[writer->used] = '\0';
}

static void Shell_Text(ShellWriter *writer, const char *s)
{
    while (*s && writer->status == SS_OK)
    {
        Shell_Put(writer, *s++);
    }
}

static void Shell_Field(ShellWriter *writer, const char *name, uint32_t number)
{
    char reversed[10];
    uint32_t count = 0;
    Shell_Text(writer, name);
    do
    {
        reversed[count++] = (char)('0' + (number % 10u));
        number /= 10u;
    } while (number);
    while (count)
    {
        Shell_Put(writer, reversed[--count]);
    }
}

static void Shell_List(ShellWriter *writer, const char *const *names)
{
    if (!names[0])
    {
        Shell_Text(writer, "none\n");
    }
    for (uint32_t i = 0; names[i] && writer->status == SS_OK; ++i)
    {
        Shell_Text(writer, names[i]);
        Shell_Put(writer, '\n');
    }
}

static uint32_t Shell_Find(const char *const *names, const char *value)
{
    for (uint32_t i = 0; names[i]; ++i)
    {
        if (Shell_Equals(value, names[i]))
        {
            return i;
        }
    }
    return UINT32_MAX;
}

static SsResult Shell_Parse(const char *line, ShellInput *input)
{
    int start = 1;
    input->count = 0;
    for (uint32_t i = 0; i < sizeof(input->line); ++i)
    {
        const uint8_t c = (uint8_t)line[i];
        if (!c || c == ' ' || c == '\t')
        {
            input->line[i] = '\0';
            start = 1;
            if (!c)
            {
                return input->count ? SS_OK : SS_INVALID;
            }
        }
        else
        {
            if (c < 33u || c > 126u || (start && input->count == 3u))
            {
                return SS_INVALID;
            }
            if (start)
            {
                input->word[input->count++] = &input->line[i];
                start = 0;
            }
            input->line[i] = (char)c;
        }
    }
    return SS_OVERFLOW;
}

#if defined(SS_LOG) || defined(SS_MPU) || defined(SS_COMMANDS)
static SsResult Shell_Number(const char *s, uint32_t *number)
{
    uint32_t value = 0;
    if (!*s)
    {
        return SS_INVALID;
    }
    while (*s)
    {
        const uint32_t digit = (uint32_t)(*s++ - '0');
        if (digit > 9u || value > (UINT32_MAX - digit) / 10u)
        {
            return SS_INVALID;
        }
        value = value * 10u + digit;
    }
    *number = value;
    return SS_OK;
}
#endif

static SsResult Shell_Apps(ShellWriter *writer, const char *action, const char *name)
{
    static const char *const phases[] = {"Stopped", "Starting", "Running", "Paused", "Stopping", "Faulted"};
    static const char *const controls[] = {"start", "stop", "pause", "resume", "restart", NULL};
    if (name)
    {
        const uint32_t target = Shell_Find(s_apps, name);
        const uint32_t command = Shell_Find(controls, action);
        if (target == UINT32_MAX || command == UINT32_MAX)
        {
            return SS_INVALID;
        }
        const SsResult status = ss_service_shell_control((SsId)target, (SsControl)command);
        if (status == SS_OK)
        {
            Shell_Text(writer, "accepted\n");
        }
        return status;
    }
    if (!Shell_Equals(action, "list"))
    {
        return SS_INVALID;
    }
    for (uint32_t i = 0; s_apps[i] && writer->status == SS_OK; ++i)
    {
        SsSnapshot view;
        const SsResult status = ss_service_shell_query(SS_QUERY_APP, i, &view);
        if (status != SS_OK)
        {
            return status;
        }
        Shell_Text(writer, s_apps[i]);
        Shell_Put(writer, ' ');
        Shell_Text(writer, view.fields[0] < 6u ? phases[view.fields[0]] : "unknown");
        Shell_Field(writer, " generation=", view.fields[1]);
        Shell_Field(writer, " faults=", view.fields[2]);
        Shell_Text(writer, view.fields[3] ? " controllable\n" : " locked\n");
    }
    return writer->status;
}

static SsResult Shell_Threads(ShellWriter *writer, const char *action)
{
    static const char *const states[] = {"Dormant", "Ready", "Waiting", "Suspended"};
    const int budget = Shell_Equals(action, "budget");
    const int stack = Shell_Equals(action, "stack");
    if (!budget && !stack && !Shell_Equals(action, "list"))
    {
        return SS_INVALID;
    }
    for (uint32_t i = 0; s_threads[i] && writer->status == SS_OK; ++i)
    {
        SsSnapshot v;
        const SsResult status = ss_service_shell_query(budget ? SS_QUERY_BUDGET : SS_QUERY_THREAD, i, &v);
        if (status != SS_OK)
        {
            return status;
        }
        Shell_Text(writer, s_threads[i]);
        if (stack)
        {
            Shell_Field(writer, " size=", v.fields[3]);
            Shell_Field(writer, " sampled_peak=", v.fields[4]);
        }
        else if (budget)
        {
            if (v.fields[1] == UINT32_MAX)
            {
                Shell_Text(writer, " thread=off");
            }
            else
            {
                Shell_Field(writer, " thread=", v.fields[1]);
            }
            if (v.fields[2] == UINT32_MAX)
            {
                Shell_Text(writer, " app=off");
            }
            else
            {
                Shell_Field(writer, " app=", v.fields[2]);
            }
            Shell_Field(writer, " exhausted=", v.fields[3]);
            Shell_Field(writer, " app_exhausted=", v.fields[4]);
            Shell_Field(writer, " missed=", v.fields[5]);
            Shell_Field(writer, " phase=", v.fields[6]);
        }
        else
        {
            Shell_Put(writer, ' ');
            Shell_Text(writer, v.fields[7] ? "Running" : (v.fields[1] < 4u ? states[v.fields[1]] : "unknown"));
            Shell_Field(writer, " priority=", v.fields[2]);
            Shell_Field(writer, " switches=", v.fields[5]);
            Shell_Field(writer, " ticks=", v.fields[6]);
        }
        Shell_Put(writer, '\n');
    }
    return writer->status;
}

static SsResult Shell_Bus(ShellWriter *writer)
{
    if (!s_routes[0])
    {
        Shell_Text(writer, "none\n");
    }
    for (uint32_t i = 0; s_routes[i] && writer->status == SS_OK; ++i)
    {
        SsSnapshot v;
        const SsResult status = ss_service_shell_query(SS_QUERY_BUS, i, &v);
        if (status != SS_OK)
        {
            return status;
        }
        Shell_Text(writer, s_routes[i]);
        Shell_Field(writer, " sent=", v.fields[0]);
        Shell_Field(writer, " received=", v.fields[1]);
        Shell_Field(writer, " lost=", v.fields[2]);
        Shell_Field(writer, " reset=", v.fields[3]);
        Shell_Put(writer, '\n');
    }
    return writer->status;
}

#ifdef SS_MPU
static SsResult Shell_Faults(ShellWriter *writer, const char *age)
{
    uint32_t index = 0;
    if (age && (Shell_Number(age, &index) != SS_OK || index >= 8u))
    {
        return SS_INVALID;
    }
    for (; index < 8u; ++index)
    {
        SsFault fault;
        const SsResult status = ss_kernel_fault_read(index, &fault);
        if (status == SS_EMPTY && !age)
        {
            break;
        }
        if (status == SS_DENIED && !age)
        {
            continue;
        }
        if (status != SS_OK)
        {
            return status;
        }
        Shell_Field(writer, "age=", index);
        Shell_Field(writer, " kind=", fault.kind);
        Shell_Field(writer, " app=", fault.app);
        Shell_Field(writer, " thread=", fault.thread);
        Shell_Field(writer, " generation=", fault.generation);
        Shell_Field(writer, " tick=", fault.tick);
        if (age)
        {
            Shell_Field(writer, " pc=", fault.pc);
            Shell_Field(writer, " sp=", fault.sp);
            Shell_Field(writer, " status=", fault.status);
            Shell_Field(writer, " address=", fault.address);
        }
        Shell_Put(writer, '\n');
        if (age)
        {
            break;
        }
    }
    if (!writer->used)
    {
        Shell_Text(writer, "none\n");
    }
    return writer->status;
}
#endif

#ifdef SS_FILESYSTEM
SsResult ss_service_fs_read(const char *name, uint32_t offset, uint8_t *out, uint32_t size)
{
    if (!name || !out)
    {
        return SS_INVALID;
    }
    const uint32_t id = Shell_Find(s_files, name);
    if (id == UINT32_MAX)
    {
        return SS_EMPTY;
    }
    const char *text = s_contents[id];
    uint32_t length = 0;
    while (text[length])
    {
        ++length;
    }
    if (offset > length || size > length - offset)
    {
        return SS_OVERFLOW;
    }
    for (uint32_t i = 0; i < size; ++i)
    {
        out[i] = (uint8_t)text[offset + i];
    }
    return SS_OK;
}
#endif

#if defined(SS_LOG) || defined(SS_TRACE)
static void Shell_Record(ShellWriter *writer, const SsRecord *record)
{
    Shell_Field(writer, "tick=", record->tick);
    Shell_Field(writer, " source=", record->source);
    Shell_Field(writer, " level=", record->level);
    Shell_Field(writer, " code=", record->code);
    Shell_Field(writer, " value=", record->value);
    Shell_Field(writer, " overwritten=", record->overwritten);
    Shell_Put(writer, '\n');
}
#endif

#ifdef SS_COMMANDS
static SsResult Shell_Custom(ShellWriter *writer, const char *app, const char *command, const char *arg)
{
    for (uint32_t i = 0; s_owners[i]; ++i)
    {
        if (!Shell_Equals(s_owners[i], app) || !Shell_Equals(s_actions[i], command))
        {
            continue;
        }
        uint32_t argument = 0;
        if ((arg != NULL) != (s_args[i] != 0u) || (arg && Shell_Number(arg, &argument) != SS_OK))
        {
            return SS_INVALID;
        }
        uint32_t ticket;
        const SsTick start = ss_kernel_time_now();
        SsResult status = ss_service_command_submit_try((SsId)i, argument, &ticket);
        if (status != SS_OK)
        {
            return status;
        }
        do
        {
            SsResponse response;
            status = ss_service_command_collect_try(ticket, &response);
            if (status == SS_OK)
            {
                Shell_Field(writer, "value=", response.value);
                Shell_Put(writer, '\n');
                return response.status;
            }
            if (status != SS_WOULD_BLOCK)
            {
                return status == SS_STALE ? SS_CANCELLED : status;
            }
            status = ss_kernel_time_sleep(1u);
            if (status != SS_OK)
            {
                return status;
            }
        } while (ss_kernel_time_now() - start < SS_COMMAND_TTL);
        return SS_TIMEOUT;
    }
    return SS_UNSUPPORTED;
}
#endif

#if defined(SS_WORK) || defined(SS_LOG) || defined(SS_TRACE) || defined(SS_WATCHDOG)
static SsResult Shell_PrintStatus(ShellWriter *writer, SsQuery kind, const char *app,
                                  const char *const *fields)
{
    const uint32_t index = app ? Shell_Find(s_apps, app) : 0u;
    if (index == UINT32_MAX)
    {
        return SS_INVALID;
    }
    SsSnapshot snapshot;
    const SsResult status = ss_service_shell_query(kind, index, &snapshot);
    if (status != SS_OK)
    {
        return status;
    }
    for (uint32_t i = 0u; fields[i] && writer->status == SS_OK; ++i)
    {
        Shell_Field(writer, fields[i], snapshot.fields[i]);
    }
    Shell_Put(writer, '\n');
    return writer->status;
}
#endif

static SsResult Shell_Execute(const ShellInput *input, ShellWriter *writer)
{
    const char *group = input->word[0];
    if (input->count == 1u)
    {
        if (!Shell_Equals(group, "help"))
        {
            return SS_INVALID;
        }
        Shell_List(writer, s_help);
        return writer->status;
    }
    const char *action = input->word[1];
    const char *arg = input->count > 2u ? input->word[2] : NULL;
    if (Shell_Equals(group, "app"))
    {
        return Shell_Apps(writer, action, arg);
    }
    if (!arg && Shell_Equals(group, "sys") && Shell_Equals(action, "info"))
    {
        Shell_Text(writer, SS_SYSTEM_INFO "\n");
    }
    else if (!arg && Shell_Equals(group, "sys") && Shell_Equals(action, "uptime"))
    {
        SsSnapshot v;
        const SsResult status = ss_service_shell_query(SS_QUERY_TIME, 0, &v);
        if (status != SS_OK)
        {
            return status;
        }
        Shell_Field(writer, "ticks=", v.fields[0]);
        Shell_Field(writer, " high=", v.fields[1]);
        Shell_Field(writer, " idle=", v.fields[2]);
        Shell_Field(writer, " high=", v.fields[3]);
        Shell_Put(writer, '\n');
    }
    else if (!arg && Shell_Equals(group, "thread"))
    {
        return Shell_Threads(writer, action);
    }
    else if (!arg && Shell_Equals(group, "device") && Shell_Equals(action, "list"))
    {
        Shell_List(writer, s_devices);
    }
    else if (!arg && Shell_Equals(group, "comm") && Shell_Equals(action, "list"))
    {
        Shell_List(writer, s_ipc);
    }
    else if (!arg && Shell_Equals(group, "bus") && Shell_Equals(action, "list"))
    {
        Shell_List(writer, s_topics);
        Shell_List(writer, s_routes);
    }
    else if (!arg && Shell_Equals(group, "bus") && Shell_Equals(action, "status"))
    {
        return Shell_Bus(writer);
    }
#ifdef SS_MPU
    else if (Shell_Equals(group, "fault") &&
             ((!arg && Shell_Equals(action, "list")) || (arg && Shell_Equals(action, "show"))))
    {
        return Shell_Faults(writer, arg);
    }
#endif
#ifdef SS_WORK
    else if (arg && Shell_Equals(group, "work") && Shell_Equals(action, "status"))
    {
        static const char *const fields[] = {
            "capacity=", " used=", " ready=", " periodic=", " events=", NULL
        };
        return Shell_PrintStatus(writer, SS_QUERY_WORK, arg, fields);
    }
#endif
#ifdef SS_LOG
    else if (arg && Shell_Equals(group, "log") && Shell_Equals(action, "status"))
    {
        static const char *const fields[] = {"capacity=", " retained=", " overwritten=", " level=", NULL};
        return Shell_PrintStatus(writer, SS_QUERY_LOG, arg, fields);
    }
    else if (arg && Shell_Equals(group, "log") && Shell_Equals(action, "level"))
    {
        uint32_t level;
        return Shell_Number(arg, &level) == SS_OK ? ss_service_log_level_set(level) : SS_INVALID;
    }
    else if (arg && Shell_Equals(group, "log") && Shell_Equals(action, "show"))
    {
        const uint32_t owner = Shell_Find(s_apps, arg);
        if (owner == UINT32_MAX)
        {
            return SS_INVALID;
        }
        for (uint32_t i = 0; i < 8u; ++i)
        {
            SsRecord record;
            const SsResult status = ss_service_log_read((SsId)owner, i, &record);
            if (status == SS_EMPTY)
            {
                break;
            }
            if (status != SS_OK)
            {
                return status;
            }
            Shell_Record(writer, &record);
        }
    }
#endif
#ifdef SS_TRACE
    else if (!arg && Shell_Equals(group, "trace"))
    {
        if (Shell_Equals(action, "status"))
        {
            static const char *const fields[] = {"capacity=", " retained=", " overwritten=", " enabled=", NULL};
            return Shell_PrintStatus(writer, SS_QUERY_TRACE, NULL, fields);
        }
        if (Shell_Equals(action, "start") || Shell_Equals(action, "stop"))
        {
            return ss_service_trace_enable((uint32_t)Shell_Equals(action, "start"));
        }
        if (!Shell_Equals(action, "show"))
        {
            return SS_INVALID;
        }
        for (uint32_t i = 0; i < 8u; ++i)
        {
            SsRecord record;
            const SsResult status = ss_service_trace_read(i, &record);
            if (status == SS_EMPTY)
            {
                break;
            }
            if (status != SS_OK)
            {
                return status;
            }
            Shell_Record(writer, &record);
        }
    }
#endif
#ifdef SS_WATCHDOG
    else if (Shell_Equals(group, "watchdog") && Shell_Equals(action, "status"))
    {
        if (arg)
        {
            static const char *const fields[] = {"monitored=", " period=", " remaining=", " expired=", NULL};
            return Shell_PrintStatus(writer, SS_QUERY_WATCHDOG, arg, fields);
        }
        uint32_t mask;
        const SsResult status = ss_service_watchdog_status(&mask);
        if (status != SS_OK)
        {
            return status;
        }
        Shell_Field(writer, "expired_mask=", mask);
        Shell_Put(writer, '\n');
    }
#endif
#ifdef SS_FILESYSTEM
    else if (!arg && Shell_Equals(group, "fs") && Shell_Equals(action, "ls"))
    {
        Shell_List(writer, s_files);
    }
    else if (arg && Shell_Equals(group, "fs") && Shell_Equals(action, "cat"))
    {
        const uint32_t id = Shell_Find(s_files, arg);
        if (id == UINT32_MAX)
        {
            return SS_EMPTY;
        }
        Shell_Text(writer, s_contents[id]);
        Shell_Put(writer, '\n');
    }
#endif
    else
    {
#ifdef SS_COMMANDS
        return Shell_Custom(writer, group, action, arg);
#else
        return SS_UNSUPPORTED;
#endif
    }
    return writer->status;
}

SsResult ss_service_shell_execute(const char *line, char *out, uint32_t capacity)
{
    if (!line || !out || !capacity)
    {
        return SS_INVALID;
    }
    ShellInput input;
    const SsResult parsed = Shell_Parse(line, &input);
    out[0] = '\0';
    if (parsed != SS_OK)
    {
        return parsed;
    }
    ShellWriter writer = {out, capacity, 0, SS_OK};
    const SsResult status = Shell_Execute(&input, &writer);
    return status == SS_OK ? writer.status : status;
}
