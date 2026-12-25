#ifndef __ADC_WITNESS_H
#define __ADC_WITNESS_H

/* Test-only, included after the ordinary supervisor's report declaration.
 * Check the full preceding publication before allowing the next one. */
typedef struct
{
    uint32_t guard, checked, first_bad, mismatches, digest, copy_digest;
    uint32_t oled_ok, oled_error, oled_attempts, tail;
    AdcWindowReport snapshot;
} AdcWitness;

_Static_assert(sizeof(AdcWitness) == 132u, "ADC witness layout");
static volatile AdcWitness s_adc_witness;

/* Initialized once. The application never stores to this entire control area. */
static volatile uint32_t s_adc_reference[23] = {
    0x74515960u, 0x74515961u, 0x74515962u, 0x74515963u,
    0x74515964u, 0x74515965u, 0x74515966u, 0x74515967u,
    0x74515968u, 0x74515969u, 0x7451596au, 0x7451596bu,
    0x7451596cu, 0x7451596du, 0x7451596eu, 0x7451596fu,
    0x74515970u, 0x74515971u, 0x74515972u, 0x74515973u,
    0x74515974u, 0x74515975u, 0x74515976u
};

static uint32_t Witness_Hash(const volatile AdcWindowReport *report)
{
    const volatile unsigned char *bytes = (const volatile unsigned char *)report;
    uint32_t digest = 2166136261u;
    for (uint32_t n = 0u; n < sizeof(*report); ++n)
    {
        digest = (digest ^ bytes[n]) * 16777619u;
    }
    return digest;
}

static void Witness_Compare(uint32_t round)
{
    if (round == 1u)
    {
        s_adc_witness.guard = 0x51ad4001u;
        s_adc_witness.tail = 0x51ad4002u;
        return;
    }
    uint32_t bad = 0u;
    for (uint32_t n = 0u; n < 23u; ++n)
    {
        if (s_adc_reference[n] != 0x74515960u + n) { bad |= 1u; }
    }
    if (s_adc_witness.guard != 0x51ad4001u || s_adc_witness.tail != 0x51ad4002u ||
        s_adc_witness.checked != round - 2u) { bad |= 2u; }
    if (s_bench_report.commit != round - 1u || s_bench_report.end_commit != round - 1u ||
        s_bench_report.rounds != round - 1u || s_bench_report.pulse != round - 1u ||
        s_bench_report.failure != 0u) { bad |= 4u; }
    if (Witness_Hash(&s_bench_report) != s_adc_witness.digest) { bad |= 8u; }
    if (round > 549u &&
        Witness_Hash(&s_adc_witness.snapshot) != s_adc_witness.copy_digest) { bad |= 16u; }
    if (bad != 0u)
    {
        if (s_adc_witness.first_bad == 0u) { s_adc_witness.first_bad = round - 1u; }
        s_adc_witness.mismatches |= bad;
    }
    s_adc_witness.checked = round - 1u;
}

/* Address 0x3c only. AE throughout, no display-on command. The ACK and
 * completion of I2C writes do not imply the panel displayed these bytes. */
static void Witness_Write(SsBusRequest *request)
{
    SsDriverPacket result;
    ++s_adc_witness.oled_attempts;
    SsResult status = ss_driver_i2c_start(SS_DEVICE_I2C2, 0x3cu, request, 6u);
    if (status == SS_OK)
    {
        for (uint32_t n = 0u; n < 96u; ++n)
        {
            status = ss_driver_bus_poll_try(SS_DEVICE_I2C2, request->generation, &result);
            if (status != SS_WOULD_BLOCK) { break; }
        }
        if (status == SS_WOULD_BLOCK)
        {
            (void)ss_driver_bus_cancel(SS_DEVICE_I2C2, request->generation);
        }
    }
    if (status == SS_OK && result.length == 0u) { ++s_adc_witness.oled_ok; }
    else if (s_adc_witness.oled_error == 0u)
    {
        s_adc_witness.oled_error = status == SS_OK ? UINT32_MAX : (uint32_t)status;
    }
}

static void Witness_Update(uint32_t round)
{
    s_adc_witness.digest = Witness_Hash(&s_bench_report);
    if (round == 549u)
    {
        s_adc_witness.snapshot = s_bench_report;
        s_adc_witness.copy_digest = s_adc_witness.digest;
    }
    switch (round)
    {
    case 3u: case 548u:
    {
        SsBusRequest setup = { .tx_length = 9u,
            .data = {0u, 0xaeu, 0x81u, 1u, 0x20u, 2u, 0xb0u, 0u, 0x10u} };
        Witness_Write(&setup);
        break;
    }
    case 4u: case 549u:
    {
        const uint32_t raw = s_bench_report.raw;
        const uint32_t hash = s_adc_witness.digest;
        SsBusRequest data = { .tx_length = 9u, .data = {
            0x40u, (uint8_t)raw, (uint8_t)(raw >> 8u), (uint8_t)round,
            (uint8_t)(round >> 8u), (uint8_t)hash, (uint8_t)(hash >> 8u),
            (uint8_t)(hash >> 16u), (uint8_t)(hash >> 24u) } };
        Witness_Write(&data);
        break;
    }
    case 5u: case 550u:
    {
        SsBusRequest off = { .tx_length = 2u, .data = {0u, 0xaeu} };
        Witness_Write(&off);
        break;
    }
    default: break;
    }
}
#endif
