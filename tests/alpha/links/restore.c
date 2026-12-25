/* Disposable TF media only. Only 32 bytes at byte offset 224 in the one
 * granted sector are changed. Keep the original entirely in this partition. */
#include "ss_services.h"
#include "ss_kernel.h"
#include "ss_media.h"
#include "ss_protection.h"

typedef struct
{
    uint32_t magic, role, error, completed, logs, calls, written, restored;
    uint32_t start, end, late, gap, unexpected, skipped, first_error, commit;
} CardReport;
typedef enum
{
    CHECK_OK, CHECK_UNEXPECTED_ACCESS, CHECK_OPEN, CHECK_FAULT, CHECK_TIMEOUT,
    CHECK_AUDIT, CHECK_REPLY, CHECK_DATA, CHECK_SUBMIT, CHECK_COLLECT
} CardResult;
static volatile CardReport s_link_report;
static uint8_t s_saved[512];

static uint32_t Card_Offset(uint32_t n)
{
    if (n < 16u) { return n * 32u; }
    if (n < 19u) { return 224u; }
    return (n - 19u) * 32u;
}

static CardResult Card_Accept(uint32_t n, const SsStorageReply *r)
{
    const uint32_t offset = Card_Offset(n);
    if (r->length != 32u || r->file != 0u || r->offset != offset) { return CHECK_REPLY; }
    for (uint32_t i = 0u; i < 32u; ++i)
    {
        if (n < 16u) { s_saved[offset+i] = r->data[i]; }
        if (n == 17u && r->data[i] != (uint8_t)(s_saved[offset+i] ^ 0x5au)) { s_link_report.unexpected = 1u; }
        if (n >= 19u && r->data[i] != s_saved[offset+i]) { return CHECK_DATA; }
    }
    if (n == 17u) { s_link_report.written = 1u - s_link_report.unexpected; }
    if (n == 34u) { s_link_report.restored = 1u; }
    return CHECK_OK;
}

static CardResult Card_Advance(SsStorageClient *client)
{
    uint32_t n = s_link_report.completed;
    if (client->active != 0u)
    {
        SsStorageReply reply = {0};
        const SsStorageResult status = ss_service_storage_collect_try(client, &reply);
        if (status == SS_STORAGE_WAIT) { return CHECK_OK; }
        if (status != SS_STORAGE_OK)
        {
            s_link_report.first_error = (uint32_t)status;
            return CHECK_COLLECT;
        }
        const CardResult accepted = Card_Accept(n, &reply);
        if (accepted != CHECK_OK) { return accepted; }
        s_link_report.completed = ++n;
        if (n == 35u) { return s_link_report.unexpected != 0u ? CHECK_DATA : CHECK_OK; }
    }
    SsStorageOp op = {.action = SS_STORAGE_READ, .file = 0u, .offset = Card_Offset(n), .length = 32u};
    if (n == 16u || n == 18u)
    {
        op.action = SS_STORAGE_WRITE;
        for (uint32_t i = 0u; i < 32u; ++i)
        {
            op.data[i] = (uint8_t)(s_saved[224u+i] ^ (n == 16u ? 0x5au : 0u));
        }
    }
    const SsStorageResult status = ss_service_storage_submit_try(client, &op);
    if (status == SS_STORAGE_OK) { ++s_link_report.calls; }
    if (status != SS_STORAGE_OK && status != SS_STORAGE_WAIT) { return CHECK_SUBMIT; }
    return CHECK_OK;
}

void Control_Run(void)
{
    const SsStorageLink link = SS_STORAGE_SAMPLES_CLIENT_INIT;
    const SsDiagnosticLane lane = SS_RECORD_JOURNAL_LOG_INIT;
    SsStorageClient client = {0};
    SsDiagnosticCounters logs = {0};
    s_link_report.magic = UINT32_C(0x43415244);
    s_link_report.role = 9u;
    s_link_report.start = ss_kernel_time_now();
    SsTick prior = s_link_report.start;
    CardResult result = CHECK_OK;
    if (ss_driver_media_try(0u, SS_MEDIA_READ, 128u, NULL) != SS_DENIED) { result = CHECK_UNEXPECTED_ACCESS; }
    else if (ss_service_storage_open(&client, link) != SS_STORAGE_OK) { result = CHECK_OPEN; }
    for (uint32_t round = 1u; result == CHECK_OK && s_link_report.completed < 35u; ++round)
    {
        const SsTick now = ss_kernel_time_now();
        const SsTick gap = now - prior;
        const SsTick phase = now % 500u;
        if (phase > s_link_report.late) { s_link_report.late = phase; }
        if (gap > s_link_report.gap) { s_link_report.gap = gap; }
        if (gap >= 520u) { ++s_link_report.skipped; }
        prior = now;
        SsSample sample = {0};
        SsFault fault;
        (void)ss_app_port_read_try(SS_PORT_COUNT, &sample);
        s_link_report.logs = sample.value;
        if (ss_kernel_fault_read(0u, &fault) == SS_OK) { result = CHECK_FAULT; }
        else if (now - s_link_report.start >= 60000u) { result = CHECK_TIMEOUT; }
        else if (ss_service_diagnostics_submit_try(lane, &logs, round, &round, sizeof(round)) !=
                 SS_DIAGNOSTIC_OK) { result = CHECK_AUDIT; }
        else { result = Card_Advance(&client); }
        if (result == CHECK_OK && s_link_report.completed < 35u) { (void)ss_kernel_job_complete(); }
    }
    if (s_link_report.restored == 1u)
    {
        for (unsigned i = 0u; i < sizeof(s_saved); ++i) { ((volatile uint8_t *)s_saved)[i] = 0u; }
    }
    s_link_report.error = (uint32_t)result;
    s_link_report.end = ss_kernel_time_now();
    __asm__ volatile("dmb" ::: "memory");
    s_link_report.commit = UINT32_C(0x43544d54);
    for (;;) { (void)ss_kernel_job_complete(); }
}
