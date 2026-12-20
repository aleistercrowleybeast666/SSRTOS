#ifndef __RECORDS_H
#define __RECORDS_H

#include <stdint.h>
#include <stddef.h>

/* Wire version 3. Little-endian values on these Cortex-M boards. */
typedef struct
{
    uint32_t round;
    uint32_t inverse;
    uint16_t channels[28];
} Telemetry;

_Static_assert(sizeof(Telemetry) == 64 && offsetof(Telemetry, inverse) == 4 &&
               offsetof(Telemetry, channels) == 8, "Telemetry layout mismatch");

static inline uint16_t Telemetry_MakeChannelValue(uint32_t round, uint32_t index)
{
    return (uint16_t)(round * 257u + index * 133u);
}
#endif
