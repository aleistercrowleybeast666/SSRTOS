/* Optional crossed pair only. This application owns one CAN controller.
 * Independent best-effort telemetry; a missing link never holds a CPU job. */
#include "ss_driver.h"

#define DUPLEX_TX @TX@u
#define DUPLEX_RX @RX@u
typedef struct
{
    uint32_t magic, commit, attempted, accepted, busy, errors;
    uint32_t received, bad, duplicate, gaps, backwards, first, last;
    uint32_t initial, recent, silence, peak, tail;
} DuplexReport;

_Static_assert(sizeof(DuplexReport) == 72u, "duplex CAN telemetry");
static volatile DuplexReport s_can_watch;

static uint32_t Duplex_Encode(uint32_t n)
{
    const uint32_t folded = n ^ (n >> 8) ^ (n >> 16) ^ 0xb7u;
    return (n << 8) | (folded & 0xffu);
}

static void Duplex_Track(uint32_t n, uint32_t value)
{
    const uint32_t seq = value >> 8;
    if (seq == 0u || value != Duplex_Encode(seq))
    {
        ++s_can_watch.bad;
        return;
    }
    if (s_can_watch.received == 0u)
    {
        s_can_watch.first = seq;
        s_can_watch.initial = n;
    }
    else if (seq == s_can_watch.last) { ++s_can_watch.duplicate; }
    else if (seq < s_can_watch.last) { ++s_can_watch.backwards; }
    else { s_can_watch.gaps += seq - s_can_watch.last - 1u; }
    s_can_watch.last = seq;
    s_can_watch.recent = n;
    ++s_can_watch.received;
    s_can_watch.silence = 0u;
}

static void Duplex_Step(uint32_t n)
{
    s_can_watch.commit = 0u;
    s_can_watch.tail = 0u;
    s_can_watch.magic = 0x44555058u;
    for (uint32_t i = 0; i < 3u; ++i)
    {
        uint32_t value = 0u;
        const SsResult r = ss_driver_can_receive_try(SS_DEVICE_CAN1, DUPLEX_RX, &value);
        if (r == SS_WOULD_BLOCK) { break; }
        if (r != SS_OK) { ++s_can_watch.errors; break; }
        Duplex_Track(n, value);
    }
    if (s_can_watch.recent != n && s_can_watch.received > 0u)
    {
        ++s_can_watch.silence;
        if (s_can_watch.silence > s_can_watch.peak) { s_can_watch.peak = s_can_watch.silence; }
    }
    ++s_can_watch.attempted;
    const SsResult sent = ss_driver_can_send(SS_DEVICE_CAN1, DUPLEX_TX, Duplex_Encode(n));
    if (sent == SS_OK) { ++s_can_watch.accepted; }
    else if (sent == SS_WOULD_BLOCK) { ++s_can_watch.busy; }
    else { ++s_can_watch.errors; }
    __asm__ volatile("dmb" ::: "memory");
    s_can_watch.tail = n;
    __asm__ volatile("dmb" ::: "memory");
    s_can_watch.commit = n;
}
