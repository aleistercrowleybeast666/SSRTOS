/* Hard-real-time observer. No storage device permission or synchronous I/O. */
#include "ss_services.h"
#include "ss_media.h"
#include "ss_kernel.h"
#include "ss_protection.h"
#include "ss_app.h"

typedef enum
{
    SUPERVISOR_OK, SUPERVISOR_ACCESS, SUPERVISOR_ACCOUNT, SUPERVISOR_LOG,
    SUPERVISOR_STATUS, SUPERVISOR_FAULT, SUPERVISOR_RESTART, SUPERVISOR_WRONG_PHASE,
    SUPERVISOR_CONTENT, SUPERVISOR_ORDER, SUPERVISOR_STARVED, SUPERVISOR_UNFINISHED
} SupervisorTrialResult;

typedef struct
{
    uint32_t magic, error, rounds, seen, latest, digest, reads, stopped;
    uint32_t starts, generation, faults, pc, log_count, first_tick, last_tick;
    uint32_t late, max_gap, missed, commit;
} TrialReport;

static volatile TrialReport s_link_report;

static SupervisorTrialResult Supervisor_Observe(uint32_t generation)
{
    SsSample trial = {0}, digest = {0};
    if (ss_app_port_read_try(SS_PORT_TRIAL, &trial) != SS_OK) { return SUPERVISOR_OK; }
    const uint32_t phase = trial.value;
    if (phase > 7u || phase == 0u || trial.generation != generation)
    {
        s_link_report.latest = phase;
        return SUPERVISOR_WRONG_PHASE;
    }
    if (s_link_report.latest == phase) { return SUPERVISOR_OK; }
    if (phase != 1u + s_link_report.latest) { return SUPERVISOR_ORDER; }
    if ((phase & 1u) != 0u)
    {
        if (ss_app_port_read_try(SS_PORT_DIGEST, &digest) != SS_OK || digest.generation != generation)
        {
            return SUPERVISOR_CONTENT;
        }
        if (phase == 1u) { s_link_report.digest = digest.value; }
        if (digest.value != s_link_report.digest) { return SUPERVISOR_CONTENT; }
        ++s_link_report.reads;
    }
    s_link_report.seen |= 1u << (phase - 1u);
    s_link_report.latest = phase;
    return SUPERVISOR_OK;
}

static SupervisorTrialResult Supervisor_CheckCard(void)
{
    SsAppStatus card = {0};
    if (ss_app_status(SS_APP_CARD, &card) != SS_OK) { return SUPERVISOR_STATUS; }
    s_link_report.generation = card.generation;
    s_link_report.faults = card.faults;
    if (card.phase == SS_APP_STOPPED)
    {
        SsFault fault;
        if (s_link_report.latest != 6u || s_link_report.starts || card.faults != 1u ||
            card.generation != 1u || ss_kernel_fault_read(0u, &fault) != SS_OK ||
            fault.app != SS_APP_CARD || fault.generation != 1u || fault.kind != 6u ||
            fault.status != 0x10000u)
        {
            return SUPERVISOR_FAULT;
        }
        s_link_report.pc = fault.pc;
        if (++s_link_report.stopped == 2u)
        {
            if (ss_app_start(SS_APP_CARD) != SS_OK) { return SUPERVISOR_RESTART; }
            ++s_link_report.starts;
        }
        return SUPERVISOR_OK;
    }
    if (card.phase != SS_APP_RUNNING || card.generation != 1u + s_link_report.starts ||
        card.faults != s_link_report.starts)
    {
        return SUPERVISOR_STATUS;
    }
    return Supervisor_Observe(card.generation);
}

static SupervisorTrialResult Supervisor_Account(SsTick now)
{
    const SsTick gap = now - s_link_report.last_tick;
    if (gap > s_link_report.max_gap) { s_link_report.max_gap = gap; }
    if (now % 500u > s_link_report.late) { s_link_report.late = now % 500u; }
    s_link_report.last_tick = now;
    SsBudget budget;
    if (ss_kernel_thread_budget(&budget) != SS_OK) { return SUPERVISOR_ACCOUNT; }
    s_link_report.missed = budget.missed_deadlines;
    if (budget.missed_deadlines || budget.app_exhaustions || budget.thread_exhaustions)
    {
        return SUPERVISOR_STARVED;
    }
    return SUPERVISOR_OK;
}

void Control_Run(void)
{
    const SsDiagnosticLane lane = SS_RECORD_JOURNAL_LOG_INIT;
    SsDiagnosticCounters logs = {0};
    SupervisorTrialResult result = SUPERVISOR_OK;
    s_link_report.magic = UINT32_C(0x57495448);
    s_link_report.first_tick = ss_kernel_time_now();
    s_link_report.last_tick = s_link_report.first_tick;
    if (ss_driver_media_try(0u, SS_MEDIA_READ, 0u, NULL) != SS_DENIED) { result = SUPERVISOR_ACCESS; }
    for (uint32_t r = 1u; r <= 28u && result == SUPERVISOR_OK; ++r)
    {
        s_link_report.rounds = r;
        result = Supervisor_Account(ss_kernel_time_now());
        if (result != SUPERVISOR_OK) { break; }
        SsSample sample = {0};
        if (ss_app_port_read_try(SS_PORT_COUNT, &sample) == SS_OK) { s_link_report.log_count = sample.value; }
        if (ss_service_diagnostics_submit_try(lane, &logs, r, &r, sizeof(r)) != SS_DIAGNOSTIC_OK)
        {
            result = SUPERVISOR_LOG;
            break;
        }
        if (r >= 2u) { result = Supervisor_CheckCard(); }
        if (r < 28u && result == SUPERVISOR_OK) { (void)ss_kernel_job_complete(); }
    }
    if (result == SUPERVISOR_OK && (s_link_report.seen != 127u || s_link_report.log_count != 27u))
    {
        result = SUPERVISOR_UNFINISHED;
    }
    s_link_report.error = (uint32_t)result;
    __asm__ volatile("dmb" ::: "memory");
    s_link_report.commit = UINT32_C(0x43544d54);
    for (;;) { (void)ss_kernel_job_complete(); }
}
