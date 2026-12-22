/* Host oracle for the TF client. Only the Cortex-M barrier is omitted in a temporary copy. */
#include <assert.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "owner_host_copy.c"

static SsTick s_tick = UINT32_C(0xfffff000);
static int s_case;
static uint32_t s_sent;
static uint32_t s_logged;
static uint32_t s_visits;

SsTick ss_kernel_time_now(void) { return s_tick; }

SsResult ss_kernel_job_complete(void)
{
    if (s_link_report.commit != 0u)
    {
        const CardReport report = s_link_report;
        uint32_t words[11];
        _Static_assert(sizeof(report) == sizeof(words), "report size");
        memcpy(words, &report, sizeof(words));
        for (unsigned i = 0; i < 11u; ++i) { printf("%" PRIu32 " ", words[i]); }
        puts("");
        exit(0);
    }
    s_tick += 100u;
    return SS_OK;
}

SsResult ss_driver_media_try(SsId device, uint32_t code, uint32_t address, uint8_t *buffer)
{
    assert(device == 0u && code == SS_MEDIA_READ && !buffer && address == 0u);
    return s_case == 1 ? SS_OK : SS_DENIED;
}

SsStorageResult ss_service_storage_open(SsStorageClient *client, SsStorageLink link)
{
    assert(!client->active && !link.write);
    return s_case == 2 ? SS_STORAGE_DENIED : SS_STORAGE_OK;
}

SsStorageResult ss_service_storage_collect_try(SsStorageClient *client, SsStorageReply *reply)
{
    assert(client->active);
    if (s_case == 9 || ++s_visits % 3u == 1u) { return SS_STORAGE_WAIT; }
    if (s_case == 3) { return SS_STORAGE_OFFLINE; }
    client->active = 0u;
    *reply = (SsStorageReply){.offset=client->offset, .length=32u};
    for (uint32_t i = 0u; i < 32u; ++i)
    {
        reply->data[i] = (uint8_t)((client->offset + i) * 13u + 5u);
    }
    if (s_case == 4) { ++reply->offset; }
    if (s_case == 5 && s_sent == 18u) { reply->data[7] ^= 1u; }
    return SS_STORAGE_OK;
}

SsStorageResult ss_service_storage_submit_try(SsStorageClient *client, const SsStorageOp *op)
{
    assert(!client->active && op->action == SS_STORAGE_READ && op->file == 0u &&
           op->length == 32u && op->offset == (s_sent % 16u) * 32u && s_sent < 48u);
    if (s_case == 6) { return SS_STORAGE_FULL; }
    ++s_sent;
    client->offset = op->offset;
    client->active = 1u;
    return SS_STORAGE_OK;
}

SsResult ss_app_port_read_try(SsId port, SsSample *sample)
{
    assert(port == SS_PORT_COUNT);
    sample->value = s_logged;
    return SS_OK;
}

SsResult ss_kernel_fault_read(uint32_t age, SsFault *out)
{
    assert(age == 0u && out != NULL);
    return s_case == 8 ? SS_OK : SS_EMPTY;
}

SsDiagnosticResult ss_service_diagnostics_submit_try(SsDiagnosticLane lane,
    SsDiagnosticCounters *counters, uint32_t code, const void *data, uint32_t length)
{
    assert(lane.kind == SS_DIAGNOSTIC_LOG && counters && code == s_logged + 1u && data && length == 4u);
    ++s_logged;
    return s_case == 7 ? SS_DIAGNOSTIC_FULL : SS_DIAGNOSTIC_OK;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    s_case = atoi(argv[1]);
    Control_Run();
    return 1;
}
