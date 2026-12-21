#ifndef __SS_DIAGNOSTICS_H
#define __SS_DIAGNOSTICS_H
#include "ss_app.h"

#define SS_DIAGNOSTIC_BYTES 48u

typedef enum
{
    SS_DIAGNOSTIC_LOG = 1,
    SS_DIAGNOSTIC_BINARY = 2,
    SS_DIAGNOSTIC_FAULT = 3
} SsDiagnosticKind;

typedef enum
{
    SS_DIAGNOSTIC_OK = 0,
    SS_DIAGNOSTIC_FULL,
    SS_DIAGNOSTIC_EMPTY,
    SS_DIAGNOSTIC_EXPIRED,
    SS_DIAGNOSTIC_INVALID,
    SS_DIAGNOSTIC_UNAVAILABLE
} SsDiagnosticResult;

typedef struct
{
    SsId port;
    SsDiagnosticKind kind;
} SsDiagnosticLane;

typedef struct
{
    uint32_t submitted;
    uint32_t dropped_full;
    uint32_t rejected;
} SsDiagnosticCounters;

typedef struct
{
    uint32_t kind;
    uint32_t code;
    uint32_t sequence;
    uint32_t length;
    uint8_t data[SS_DIAGNOSTIC_BYTES];
} SsDiagnosticRecord;

#ifdef __cplusplus
extern "C" {
#endif
/* One counters object per producer thread. At most one queue operation.
 * The background consumer decides when and where to persist a record. */
SsDiagnosticResult ss_service_diagnostics_submit_try(SsDiagnosticLane lane,
    SsDiagnosticCounters *counters, uint32_t code, const void *data, uint32_t length);
SsDiagnosticResult ss_service_diagnostics_take_try(SsDiagnosticLane lane,
    SsDiagnosticRecord *record, SsRecordInfo *info);
#ifdef __cplusplus
}
#endif
#endif
