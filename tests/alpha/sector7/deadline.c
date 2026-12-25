/* Deterministic post-write cancellation boundary using the same SDK worker,
 * a 32-byte RAM medium and the existing one-slot test fabric. No probe. */
#include "test_ports.inc"
#include "test_device.inc"

static void Sector_TryDeadline(uint32_t steps, uint32_t limit, uint32_t collect)
{
    const SsStorageLink link = {.request = 0u, .response = 1u, .timeout_ticks = limit, .write = 1u};
    const SsMediaExtent file = {.first = 7u, .count = 1u};
    SsMediaVolume volume = {.files = &file, .count = 1u};
    SsStorageWorker worker = {.server = {.link = link}};
    SsStorageClient client = {0};
    SsStorageReply reply = {0};
    const SsStorageOp op = {.action = SS_STORAGE_WRITE, .length = 16u,
        .data = {'S', 'S', 'R', 'T', 'O', 'S', '-', 'H', '7', '-', '0', '1', 0xa5u, 0x5au, 0x39u, 0xc6u}};
    memset(s_ports, 0, sizeof(s_ports));
    memset(s_medium, 0xff, sizeof(s_medium));
    s_tick = UINT32_MAX - 65u;
    s_count = 0u;
    s_stop = steps == 3u ? SS_FAULT : SS_OK;
    assert(ss_service_storage_open(&client, link) == SS_STORAGE_OK);
    const SsTick start = ++s_tick;
    assert(ss_service_storage_submit_try(&client, &op) == SS_STORAGE_OK);
    for (uint32_t i = 0u; i < steps; ++i)
    {
        s_tick = start + 20u + (i / 2u) * 60u;
        assert(ss_service_storage_advance_try(&worker, ss_service_media_step, &volume) == SS_STORAGE_WAIT);
    }
    /* 1 read open, 2 staged, 3 program in flight, 4 written,
     * 5 verification started. Only step six can acknowledge. */
    if (steps < 5u || collect == 0u)
    {
        s_tick = start + limit;
        assert(ss_service_storage_advance_try(&worker, ss_service_media_step, &volume) == SS_STORAGE_TIMEOUT);
        assert(worker.quarantined == (uint32_t)(steps >= 3u));
        assert(worker.server.reply.status == (steps >= 3u ? SS_STORAGE_QUARANTINED : SS_STORAGE_TIMEOUT));
        assert(ss_service_storage_collect_try(&client, &reply) == SS_STORAGE_TIMEOUT);
    }
    else
    {
        s_tick = start + collect - 1u;
        assert(ss_service_storage_advance_try(&worker, ss_service_media_step, &volume) == SS_STORAGE_OK);
        if (collect >= limit) { ++s_tick; }
        const SsStorageResult expect = collect < limit ? SS_STORAGE_OK : SS_STORAGE_TIMEOUT;
        assert(ss_service_storage_collect_try(&client, &reply) == expect);
        assert(worker.quarantined == 0u && worker.server.reply.status == SS_STORAGE_OK);
    }
    assert(s_active == 0u && worker.active == 0u && client.active == 0u);
    assert(s_count == (uint32_t)(steps >= 3u));
    for (uint32_t i = 0u; i < BLOCK; ++i)
    {
        assert(s_medium[i] == ((steps >= 3u && i < 16u) ? op.data[i] : 0xffu));
    }
}

int main(void)
{
    for (uint32_t i = 1u; i <= 5u; ++i) { Sector_TryDeadline(i, 180u, 0u); }
    Sector_TryDeadline(5u, 180u, 179u);
    Sector_TryDeadline(5u, 180u, 180u);
    Sector_TryDeadline(5u, 600u, 241u);
    puts("PASS 8 deadline timings including rollover and cancellation during verification");
    return 0;
}
