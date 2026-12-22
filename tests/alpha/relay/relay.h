#ifndef __RELAY_H
#define __RELAY_H

#include "ss_kernel.h"
#include "ss_driver.h"

#define RELAY_ROUNDS 48u
#define RELAY_REQUEST_ID 0x123u
#define RELAY_REPLY_ID 0x124u
#define RELAY_SYNC_1 0xa5u
#define RELAY_SYNC_2 0x5au
#define RELAY_BEGIN UINT32_C(0x524c5931)
#define RELAY_END UINT32_C(0x524c5945)
#define RELAY_WAIT_TICKS 240000u
#define RELAY_GAP_TICKS 2000u

typedef enum
{
    RELAY_OK, RELAY_JOB, RELAY_LATE, RELAY_WAIT, RELAY_CAN_SEND, RELAY_CAN_READ,
    RELAY_REQUEST, RELAY_REPLY, RELAY_UART_TX, RELAY_UART_RX, RELAY_BYTE,
    RELAY_DISPLAY_START, RELAY_DISPLAY_WRITE, RELAY_DISPLAY_STOP
} RelayResult;

typedef struct
{
    uint32_t magic, error, sent, received, digest, first, last, max_gap;
    uint32_t missed, auxiliary, commit;
} RelayReport;

static inline uint8_t Relay_Encode(uint32_t round)
{
    return (uint8_t)(0xc0u | round);
}

static inline uint8_t Relay_Echo(uint8_t code)
{
    return (uint8_t)(code ^ 0x5au);
}

static inline uint32_t Relay_Frame(uint32_t round, uint8_t code)
{
    return UINT32_C(0x53000000) | (round << 16) | ((uint32_t)code << 8) | (code ^ 255u);
}

/* Only generated values travel between boards. No card data or digest is sent. */
static inline void Relay_Accept(volatile RelayReport *report, uint32_t round)
{
    const SsTick now = ss_kernel_time_now();
    if (round == 1u)
    {
        report->digest = UINT32_C(2166136261);
        report->first = now;
    }
    else if (now - report->last > report->max_gap) { report->max_gap = now - report->last; }
    report->last = now;
    report->digest = (report->digest ^ Relay_Frame(round, Relay_Echo(Relay_Encode(round)))) *
                     UINT32_C(16777619);
    ++report->received;
}

static inline void Relay_Commit(volatile RelayReport *report, RelayResult result)
{
    report->error = (uint32_t)result;
    __asm__ volatile("dmb" ::: "memory");
    report->commit = RELAY_END;
}

#endif
