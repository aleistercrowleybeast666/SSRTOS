/* Protected TF fixture. Reassemble LBA 0 in order without keeping its contents. */
#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_media.h"
#include "ss_protection.h"

typedef struct
{
    uint32_t magic, role, failure, chunks, logs, digest, first, last, started, finished, commit;
} CardReport;

static volatile CardReport s_link_report;

typedef enum
{
    CARD_PROGRESS = 0,
    CARD_PEER_ALLOWED = 1,
    CARD_OPEN_FAILED,
    CARD_FAILED,
    CARD_WRONG_SLICE,
    CARD_CHANGED,
    CARD_NOT_SUBMITTED,
    CARD_AUDIT_FAILED,
    CARD_FAULT,
    CARD_TOO_SLOW
} CardCheckResult;

static uint32_t Card_Mix(uint32_t state, uint32_t value)
{
    return (state ^ value) * UINT32_C(16777619);
}

static CardCheckResult Card_TryAdvance(SsStorageClient *client, uint32_t *sector)
{
    if (client->active != 0u)
    {
        SsStorageReply reply;
        const SsStorageResult result = ss_service_storage_collect_try(client, &reply);
        if (result == SS_STORAGE_WAIT) { return CARD_PROGRESS; }
        if (result != SS_STORAGE_OK) { return CARD_FAILED; }
        if (reply.length != 32u || reply.file != 0u ||
            reply.offset != (s_link_report.chunks % 16u) * 32u) { return CARD_WRONG_SLICE; }
        for (uint32_t i = 0u; i < 32u; ++i) { *sector = Card_Mix(*sector, reply.data[i]); }
        ++s_link_report.chunks;
        if (s_link_report.chunks % 16u == 0u)
        {
            if (s_link_report.chunks == 16u) { s_link_report.first = *sector; }
            if (s_link_report.first != *sector) { return CARD_CHANGED; }
            s_link_report.last = *sector;
            s_link_report.digest = Card_Mix(s_link_report.digest, *sector);
            *sector = UINT32_C(2166136261);
        }
    }
    if (s_link_report.chunks < 48u && client->active == 0u)
    {
        const SsStorageOp op = {.action = SS_STORAGE_READ, .file = 0u,
            .offset = (s_link_report.chunks % 16u) * 32u, .length = 32u};
        const SsStorageResult result = ss_service_storage_submit_try(client, &op);
        if (result != SS_STORAGE_OK && result != SS_STORAGE_WAIT) { return CARD_NOT_SUBMITTED; }
    }
    return CARD_PROGRESS;
}

void Control_Run(void)
{
    const SsStorageLink link = SS_STORAGE_SAMPLES_CLIENT_INIT;
    const SsDiagnosticLane lane = SS_RECORD_JOURNAL_LOG_INIT;
    SsStorageClient client = {0};
    SsDiagnosticCounters logs = {0};
    uint32_t sector = UINT32_C(2166136261);
    s_link_report.magic = UINT32_C(0x414c4e4b);
    s_link_report.role = 8u;
    s_link_report.started = ss_kernel_time_now();
    s_link_report.digest = UINT32_C(2166136261);
    CardCheckResult result = CARD_PROGRESS;
    if (ss_driver_media_try(0u, SS_MEDIA_READ, 0u, NULL) != SS_DENIED) { result = CARD_PEER_ALLOWED; }
    else if (ss_service_storage_open(&client, link) != SS_STORAGE_OK) { result = CARD_OPEN_FAILED; }
    for (uint32_t round = 1u; result == CARD_PROGRESS && s_link_report.chunks < 48u; ++round)
    {
        SsSample sample = {0};
        SsFault fault;
        (void)ss_app_port_read_try(SS_PORT_COUNT, &sample);
        s_link_report.logs = sample.value;
        if (ss_kernel_fault_read(0u, &fault) == SS_OK) { result = CARD_FAULT; }
        else if (ss_kernel_time_now() - s_link_report.started >= 120000u) { result = CARD_TOO_SLOW; }
        else if (ss_service_diagnostics_submit_try(lane, &logs, round, &round, sizeof(round)) !=
                 SS_DIAGNOSTIC_OK) { result = CARD_AUDIT_FAILED; }
        else { result = Card_TryAdvance(&client, &sector); }
        if (result == CARD_PROGRESS && s_link_report.chunks < 48u) { (void)ss_kernel_job_complete(); }
    }
    s_link_report.failure = (uint32_t)result;
    s_link_report.finished = ss_kernel_time_now();
    __asm__ volatile("dmb" ::: "memory");
    s_link_report.commit = UINT32_C(0x43544d54);
    for (;;) { (void)ss_kernel_job_complete(); }
}
