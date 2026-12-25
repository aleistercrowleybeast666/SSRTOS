/* Only record the step timeline of the one authorized write. The adapter
 * never sees a debugger trigger or a modified deadline. */
static volatile uint32_t s_progress[8];

static SsStorageResult Card_Measure(void *context, SsStoragePhase phase,
                                    const SsStorageOp *op, uint8_t *output)
{
    if (op->action != SS_STORAGE_WRITE)
    {
        return ss_service_media_step(context, phase, op, output);
    }
    if (phase == SS_STORAGE_BEGIN) { s_progress[0] = ss_kernel_time_now(); }
    const SsStorageResult result = ss_service_media_step(context, phase, op, output);
    ++s_progress[1];
    if (phase == SS_STORAGE_ABORT) { ++s_progress[2]; }
    s_progress[3] = (uint32_t)result;
    s_progress[4] = ss_kernel_time_now();
    const uint32_t frame = (s_progress[4] - s_progress[0]) / 60u;
    if (frame < 3u) { ++s_progress[5u + frame]; }
    return result;
}
