    /* This second profile checks regular operation and the driver's own
     * erase verification. No reissue, and every job has a work limit. */
    s_blocked[0] = ss_kernel_time_now();
    for (uint32_t job = 0u; job < 17u; ++job)
    {
        const SsTick start = ss_kernel_time_now();
        for (uint32_t n = 0u; n < 256u && ss_kernel_time_now() - start < 6u; ++n)
        {
            const SsResult result = ss_driver_media_try(SS_STORAGE_DEVICE,
                SS_MEDIA_ERASE | SS_MEDIA_POLL, 0x7000u, NULL);
            ++s_blocked[1];
            if (result == SS_WOULD_BLOCK) { continue; }
            if (result == SS_OK) { s_blocked[2] = ss_kernel_time_now(); }
            else { s_blocked[3] = (uint32_t)result; }
            return;
        }
        (void)ss_kernel_job_complete();
    }
    s_blocked[3] = 6u;
