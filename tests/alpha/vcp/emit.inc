/* Test only. Include after the common ADC witness comparison.
 * Transmit the frozen round 549, never a partially updated live report.
 * Each job makes at most four non-blocking sends. */
static void Witness_Update(uint32_t round)
{
    static uint32_t frame[27];
    s_adc_witness.digest = Witness_Hash(&s_bench_report);
    if (round == 549u)
    {
        s_adc_witness.snapshot = s_bench_report;
        s_adc_witness.copy_digest = s_adc_witness.digest;
        frame[0] = 0x39564353u;
        frame[1] = s_adc_witness.copy_digest;
        frame[2] = s_adc_witness.mismatches;
        const volatile unsigned char *src = (const volatile unsigned char *)&s_adc_witness.snapshot;
        unsigned char *dst = (unsigned char *)&frame[3];
        for (uint32_t i = 0u; i < sizeof(AdcWindowReport); ++i) { dst[i] = src[i]; }
        frame[26] = 0x21534356u;
    }
    if (round < 549u || s_adc_witness.tx_error != 0u) { return; }
    const unsigned char *bytes = (const unsigned char *)frame;
    for (uint32_t i = 0u; i < 4u && s_adc_witness.tx_bytes < sizeof(frame); ++i)
    {
        ++s_adc_witness.tx_attempts;
        const SsResult r = ss_driver_uart_send_try(SS_DEVICE_USART2, bytes[s_adc_witness.tx_bytes]);
        if (r == SS_WOULD_BLOCK) { break; }
        if (r != SS_OK)
        {
            s_adc_witness.tx_error = (uint32_t)r;
            return;
        }
        ++s_adc_witness.tx_bytes;
    }
}
#endif
