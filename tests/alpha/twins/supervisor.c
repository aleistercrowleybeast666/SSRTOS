/* The supervisor only sees two fixed-size service links. No peripheral rights. */
#include "ss_services.h"
#include "ss_protection.h"
#include "ss_app.h"
#include "ss_kernel.h"
#include "ss_media.h"

typedef struct
{
    uint32_t magic, role, error, rounds, tf, nor, busy, stale;
    uint32_t faults, stopped, started, generation, first_nor, last_nor, tf_hash, nor_during_stop;
    uint32_t start, end, late, gap, missed, commit;
} TwinReport;
static volatile TwinReport s_link_report;
typedef enum
{
    TWIN_OK, TWIN_ACCESS, TWIN_OPEN, TWIN_STATUS, TWIN_RESTART, TWIN_PHASE,
    TWIN_RECEIVE, TWIN_METADATA, TWIN_CONTENT, TWIN_SUBMIT, TWIN_PRESSURE, TWIN_FAULT
} TwinResult;

static uint32_t Twin_Digest(const uint8_t *data, uint32_t hash)
{
    for (unsigned i = 0; i < 32u; ++i) { hash = (hash ^ data[i])*16777619u; }
    return hash;
}

static TwinResult Twin_Transfer(SsStorageClient *link, uint32_t is_card)
{
    uint32_t offset = is_card != 0u ? s_link_report.tf * 32u : 0u;
    if (link->active)
    {
        SsStorageReply r = {0};
        const SsStorageResult result = ss_service_storage_collect_try(link, &r);
        if (result == SS_STORAGE_WAIT) { return TWIN_OK; }
        if (result != SS_STORAGE_OK) { s_link_report.stale = (uint32_t)result; return TWIN_RECEIVE; }
        if (r.length != 32u || r.file != 0u || r.offset != offset) { return TWIN_METADATA; }
        if (is_card != 0u)
        {
            s_link_report.tf_hash = Twin_Digest(r.data, s_link_report.tf_hash);
            ++s_link_report.tf;
            offset += 32u;
        }
        else
        {
            const uint32_t digest = Twin_Digest(r.data, 2166136261u);
            if (s_link_report.nor == 0u) { s_link_report.first_nor = digest; }
            if (s_link_report.first_nor != digest) { return TWIN_CONTENT; }
            ++s_link_report.nor;
            s_link_report.last_nor = digest;
            if (s_link_report.stopped != 0u && !s_link_report.started) { ++s_link_report.nor_during_stop; }
        }
    }
    if ((is_card != 0u ? s_link_report.tf : s_link_report.nor) >= (is_card != 0u ? 16u : 26u))
    {
        return TWIN_OK;
    }
    const SsStorageOp op = {.action = SS_STORAGE_READ, .file = 0u, .offset = offset, .length = 32u};
    const SsStorageResult r = ss_service_storage_submit_try(link, &op);
    if (r == SS_STORAGE_WAIT) { return TWIN_OK; }
    if (r != SS_STORAGE_OK) { return TWIN_SUBMIT; }
    if (ss_service_storage_submit_try(link, &op) != SS_STORAGE_BUSY) { return TWIN_PRESSURE; }
    ++s_link_report.busy;
    return TWIN_OK;
}

static TwinResult Twin_Supervise(uint32_t round)
{
    SsAppStatus a = {0};
    SsAppStatus b = {0};
    if (ss_app_status(SS_APP_CARD, &a) != SS_OK || ss_app_status(SS_APP_AUDIT, &b) != SS_OK)
    {
        return TWIN_STATUS;
    }
    if (round >= 2u && (b.phase != SS_APP_RUNNING || b.generation != 1u || b.faults != 0u))
    {
        return TWIN_PHASE;
    }
    if (round >= 3u && round <= 7u)
    {
        SsFault fault;
        if (a.phase != SS_APP_STOPPED || a.generation != 1u || a.faults != 1u ||
            ss_kernel_fault_read(0u, &fault) != SS_OK || fault.app != SS_APP_CARD)
        {
            return TWIN_FAULT;
        }
        s_link_report.faults = a.faults;
        ++s_link_report.stopped;
        if (round == 7u)
        {
            if (ss_app_start(SS_APP_CARD) != SS_OK) { return TWIN_RESTART; }
            s_link_report.started = 1u;
        }
    }
    if (round >= 9u)
    {
        s_link_report.generation = a.generation;
        if (a.phase != SS_APP_RUNNING || a.generation != 2u || a.faults != 1u) { return TWIN_RESTART; }
    }
    return TWIN_OK;
}

void Control_Run(void)
{
    const SsStorageLink one = SS_STORAGE_SAMPLES_CLIENT_INIT;
    const SsStorageLink two = SS_STORAGE_JOURNAL_CLIENT_INIT;
    SsStorageClient card = {0}, nor = {0};
    s_link_report.magic = 0x5354574eu;
    s_link_report.role = 10u;
    s_link_report.tf_hash = 2166136261u;
    s_link_report.start = ss_kernel_time_now();
    SsTick prior = s_link_report.start;
    TwinResult result = TWIN_OK;
    if (ss_driver_media_try(0u, SS_MEDIA_READ, 0x7000u, NULL) != SS_DENIED ||
        ss_driver_media_try(1u, SS_MEDIA_READ, 0u, NULL) != SS_DENIED) { result = TWIN_ACCESS; }
    else if (ss_service_storage_open(&card, one) != SS_STORAGE_OK ||
             ss_service_storage_open(&nor, two) != SS_STORAGE_OK) { result = TWIN_OPEN; }
    for (uint32_t round = 1u; result == TWIN_OK && round <= 36u; ++round)
    {
        s_link_report.rounds = round;
        const SsTick now = ss_kernel_time_now();
        const SsTick gap = now - prior;
        if (now % 500u > s_link_report.late) { s_link_report.late = now % 500u; }
        if (gap > s_link_report.gap) { s_link_report.gap = gap; }
        if (gap >= 520u) { ++s_link_report.missed; }
        prior = now;
        result = Twin_Supervise(round);
        if (result == TWIN_OK) { result = Twin_Transfer(&nor, 0u); }
        if (result == TWIN_OK && round >= 9u) { result = Twin_Transfer(&card, 1u); }
        if (result == TWIN_OK && round < 36u) { (void)ss_kernel_job_complete(); }
    }
    s_link_report.error = (uint32_t)result;
    s_link_report.end = ss_kernel_time_now();
    __asm__ volatile("dmb" ::: "memory");
    s_link_report.commit = 0x43544d54u;
    for (;;) { (void)ss_kernel_job_complete(); }
}
