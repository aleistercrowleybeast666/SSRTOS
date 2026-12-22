/* Test-only sector-7 client. Must observe every byte before the single
 * operation. The volatile permit is zero on every boot and application start. */
#if SECTOR_ERASE
static volatile SsFault s_saved;
static volatile uint32_t s_generation[4];

static void Control_Recover(uint32_t *errors)
{
    SsAppStatus status;
    if (ss_app_status(SS_APP_CARD, &status) != SS_OK) { ++*errors; return; }
    if (s_generation[0] == 0u && status.phase == SS_APP_STOPPED)
    {
        SsFault prior;
        if (status.generation != 1u || status.faults != 1u ||
            ss_kernel_fault_read(0u, &prior) != SS_OK || prior.kind != 6u ||
            prior.app != SS_APP_CARD || prior.generation != 1u) { ++*errors; return; }
        s_saved = prior;
        s_generation[0] = status.generation;
        if (ss_app_start(SS_APP_CARD) != SS_OK) { ++*errors; }
    }
    else if (s_generation[0] == 1u)
    {
        if (status.generation != 2u || status.phase != SS_APP_RUNNING) { ++*errors; return; }
        s_generation[1] = status.generation;
        s_generation[2] = status.faults;
        ++s_generation[3];
    }
}
#else
static volatile uint32_t s_sector_permit;
static volatile uint32_t s_issued;
#endif

static uint8_t Control_Compare(const SsStorageReply *reply, uint32_t seen)
{
    if (seen == 128u) { return (uint8_t)(!SECTOR_ERASE && reply->length == 16u); }
    if (reply->length != 32u) { return 0u; }
    for (uint32_t i = 0u; i < 32u; ++i)
    {
        const uint8_t want = (SECTOR_ERASE ? seen == 0u : seen == 129u) && i < 16u ?
                             Sector_Marker(i) : 0xffu;
        if (reply->data[i] != want) { return 0u; }
    }
    return 1u;
}

static void Control_Sample(SsStorageClient *client, uint32_t *success, uint32_t *errors)
{
    if (*errors != 0u) { return; }
    if (client->active != 0u)
    {
        SsStorageReply reply;
        const SsStorageResult r = ss_service_storage_collect_try(client, &reply);
        if (r == SS_STORAGE_WAIT) { return; }
        if (r != SS_STORAGE_OK || !Control_Compare(&reply, *success)) { ++*errors; return; }
        ++*success;
    }
    if (*success == (SECTOR_ERASE ? 128u : 257u)) { return; }
    SsStorageOp request = {.action = SS_STORAGE_READ, .file = 0u, .length = 32u};
    if (*success < 128u) { request.offset = *success * 32u; }
#if !SECTOR_ERASE
    else if (*success == 128u)
    {
        if (s_sector_permit != SECTOR_PERMIT || s_issued != 0u) { return; }
        s_sector_permit = 0u;
        ++s_issued;
        request.action = SS_STORAGE_WRITE;
        request.length = 16u;
        for (uint32_t i = 0u; i < 16u; ++i) { request.data[i] = Sector_Marker(i); }
    }
    else { request.offset = (*success - 129u) * 32u; }
#endif
    const SsStorageResult submitted = ss_service_storage_submit_try(client, &request);
    if (submitted == SS_STORAGE_WAIT && request.action == SS_STORAGE_READ) { return; }
    if (submitted != SS_STORAGE_OK) { ++*errors; }
}
