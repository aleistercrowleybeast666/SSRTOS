#include "ss_diagnostics.h"

_Static_assert(sizeof(SsDiagnosticRecord) == 64u, "diagnostics v1 wire size");

static void Diagnostic_Increment(uint32_t *count)
{
    if (*count != UINT32_MAX) { ++*count; }
}

static SsDiagnosticResult Diagnostic_CheckLane(SsDiagnosticLane lane)
{
    if (lane.port == SS_CORE_INVALID_ID || lane.kind < SS_DIAGNOSTIC_LOG ||
        lane.kind > SS_DIAGNOSTIC_FAULT)
    {
        return SS_DIAGNOSTIC_INVALID;
    }
    return SS_DIAGNOSTIC_OK;
}

SsDiagnosticResult ss_service_diagnostics_submit_try(SsDiagnosticLane lane,
    SsDiagnosticCounters *counters, uint32_t code, const void *data, uint32_t length)
{
    if (counters == NULL) { return SS_DIAGNOSTIC_INVALID; }
    if (Diagnostic_CheckLane(lane) != SS_DIAGNOSTIC_OK ||
        length > SS_DIAGNOSTIC_BYTES || (length != 0u && data == NULL))
    {
        Diagnostic_Increment(&counters->rejected);
        return SS_DIAGNOSTIC_INVALID;
    }
    SsDiagnosticRecord wire = {
        .kind = (uint32_t)lane.kind,
        .code = code,
        .sequence = counters->submitted,
        .length = length
    };
    Diagnostic_Increment(&wire.sequence);
    const uint8_t *input = data;
    for (uint32_t i = 0u; i < length; ++i) { wire.data[i] = input[i]; }
    SsDelivery delivery;
    const SsResult status = ss_app_port_write_bytes(lane.port, &wire, sizeof(wire), &delivery);
    if (status == SS_OK)
    {
        Diagnostic_Increment(&counters->submitted);
        return SS_DIAGNOSTIC_OK;
    }
    if (status == SS_FULL)
    {
        Diagnostic_Increment(&counters->dropped_full);
        return SS_DIAGNOSTIC_FULL;
    }
    Diagnostic_Increment(&counters->rejected);
    return SS_DIAGNOSTIC_UNAVAILABLE;
}

SsDiagnosticResult ss_service_diagnostics_take_try(SsDiagnosticLane lane,
    SsDiagnosticRecord *record, SsRecordInfo *info)
{
    if (record == NULL || info == NULL || Diagnostic_CheckLane(lane) != SS_DIAGNOSTIC_OK)
    {
        return SS_DIAGNOSTIC_INVALID;
    }
    SsDiagnosticRecord wire;
    SsRecordInfo meta;
    const SsResult status = ss_app_port_read_bytes_try(lane.port, &wire, sizeof(wire), &meta);
    if (status == SS_EMPTY) { return SS_DIAGNOSTIC_EMPTY; }
    if (status == SS_EXPIRED) { return SS_DIAGNOSTIC_EXPIRED; }
    if (status != SS_OK) { return SS_DIAGNOSTIC_UNAVAILABLE; }
    if (meta.schema_version != 1u || wire.kind != (uint32_t)lane.kind ||
        wire.length > SS_DIAGNOSTIC_BYTES)
    {
        return SS_DIAGNOSTIC_INVALID;
    }
    *record = wire;
    *info = meta;
    return SS_DIAGNOSTIC_OK;
}
