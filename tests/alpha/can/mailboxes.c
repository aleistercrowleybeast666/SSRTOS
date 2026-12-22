/* Trusted Standard bench only. Raw reads are limited to status and timing.
 * Only the official driver may enqueue frames or consume the receive FIFO. */
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "link_role.h"

#define TRIAL_N 8192u
#define BITMAP_N (TRIAL_N / 32u)
#define TRIAL_TX ((ALPHA_ROLE == 1) ? 291u : 292u)
#define TRIAL_RX (583u - TRIAL_TX)
#define TRIAL_START UINT32_C(0x53535231)
#define TRIAL_ACK UINT32_C(0x53535232)

typedef enum
{
    TRIAL_OK, TRIAL_SETUP, TRIAL_SYNC, TRIAL_SUBMIT, TRIAL_RX_FAILED, TRIAL_TX_TIMEOUT,
    TRIAL_AMBIGUOUS, TRIAL_CLOCK
} CanTrialResult;

typedef struct
{
    uint32_t magic, role, error, begin, end, mcr, btr, esr;
    uint32_t attempts, accepted, busy, sent, lost, errors, ambiguous;
    uint32_t received, bad, duplicate, overrun, late, last_tsr, commit;
    uint32_t success[BITMAP_N], arbitration[BITMAP_N], failed[BITMAP_N], rx[BITMAP_N];
} CanTrial;
static volatile CanTrial s_mailbox_report;

static uint32_t Can_Read(uint32_t offset)
{
    return *(volatile const uint32_t *)(uintptr_t)(UINT32_C(0x40006400) + offset);
}

static uint32_t Can_Record(volatile uint32_t *map, uint32_t n)
{
    const uint32_t index = (n - 1u) / 32u;
    const uint32_t bit = 1u << ((n - 1u) % 32u);
    const uint32_t previous = map[index] & bit;
    map[index] |= bit;
    return previous;
}

static CanTrialResult Can_Sync(void)
{
    const SsTick start = ss_kernel_time_now();
    if (ALPHA_ROLE == 1 && ss_driver_can_send(LINK_DEVICE, TRIAL_TX, TRIAL_START) != SS_OK)
    {
        return TRIAL_SUBMIT;
    }
    for (uint32_t i = 0u; i < 90000u && ss_kernel_time_now() - start < 160000u; ++i)
    {
        uint32_t v;
        const SsResult r = ss_driver_can_receive_try(LINK_DEVICE, TRIAL_RX, &v);
        if (r == SS_OK && v == (ALPHA_ROLE == 1 ? TRIAL_ACK : TRIAL_START))
        {
            if (ALPHA_ROLE == 2 && ss_driver_can_send(LINK_DEVICE, TRIAL_TX, TRIAL_ACK) != SS_OK)
            {
                return TRIAL_SUBMIT;
            }
            (void)ss_kernel_time_sleep(10u);
            return TRIAL_OK;
        }
        if (r != SS_OK && r != SS_WOULD_BLOCK) { return TRIAL_RX_FAILED; }
        (void)ss_kernel_time_sleep(2u);
    }
    return TRIAL_SYNC;
}

static CanTrialResult Can_Receive(void)
{
    if ((Can_Read(12u) & 16u) != 0u) { s_mailbox_report.overrun = 1u; }
    for (uint32_t i = 0u; i < 3u; ++i)
    {
        uint32_t value;
        const SsResult r = ss_driver_can_receive_try(LINK_DEVICE, TRIAL_RX, &value);
        if (r == SS_WOULD_BLOCK) { break; }
        if (r != SS_OK) { return TRIAL_RX_FAILED; }
        const uint32_t n = value >> 16;
        if (n == 0u || n > TRIAL_N || (value & 65535u) != (n ^ 65535u))
        {
            ++s_mailbox_report.bad;
        }
        else if (Can_Record(s_mailbox_report.rx, n)) { ++s_mailbox_report.duplicate; }
        else { ++s_mailbox_report.received; }
    }
    return TRIAL_OK;
}

static CanTrialResult Can_Classify(uint32_t n, uint32_t tsr)
{
    s_mailbox_report.last_tsr = tsr;
    switch (tsr & 14u)
    {
        case 2u:
            ++s_mailbox_report.sent;
            (void)Can_Record(s_mailbox_report.success, n);
            return TRIAL_OK;
        case 4u:
            ++s_mailbox_report.lost;
            (void)Can_Record(s_mailbox_report.arbitration, n);
            return TRIAL_OK;
        case 8u:
            ++s_mailbox_report.errors;
            (void)Can_Record(s_mailbox_report.failed, n);
            return TRIAL_OK;
        default:
            ++s_mailbox_report.ambiguous;
            return TRIAL_AMBIGUOUS;
    }
}

static CanTrialResult Can_Send(uint32_t n)
{
    const uint32_t payload = (n << 16) | (n ^ 65535u);
    ++s_mailbox_report.attempts;
    const SsResult r = ss_driver_can_send(LINK_DEVICE, TRIAL_TX, payload);
    if (r == SS_WOULD_BLOCK)
    {
        ++s_mailbox_report.busy;
        return TRIAL_OK;
    }
    if (r != SS_OK) { return TRIAL_SUBMIT; }
    ++s_mailbox_report.accepted;
    const SsTick t = ss_kernel_time_now();
    for (uint32_t i = 0u; i < 100000u; ++i)
    {
        const uint32_t tsr = Can_Read(8u);
        if ((tsr & UINT32_C(0x04000001)) == UINT32_C(0x04000001)) { return Can_Classify(n, tsr); }
        if ((i & 127u) == 0u && ss_kernel_time_now() - t >= 5u) { break; }
    }
    return TRIAL_TX_TIMEOUT;
}

static CanTrialResult Can_Exercise(void)
{
    if ((s_mailbox_report.mcr & 19u) != 16u || s_mailbox_report.btr != UINT32_C(0x001c0002))
    {
        return TRIAL_SETUP;
    }
    const CanTrialResult sync = Can_Sync();
    if (sync != TRIAL_OK) { return sync; }
    const SsTick begin = ss_kernel_time_now();
    s_mailbox_report.begin = begin;
    for (uint32_t n = 1u; n <= TRIAL_N; ++n)
    {
        uint32_t polls = 0u;
        SsTick age;
        do
        {
            if (Can_Receive() != TRIAL_OK) { return TRIAL_RX_FAILED; }
            age = ss_kernel_time_now() - begin;
            if (++polls >= 5000u) { return TRIAL_CLOCK; }
        } while (age < n);
        if (age > n) { ++s_mailbox_report.late; }
        const CanTrialResult tx = Can_Send(n);
        if (tx != TRIAL_OK) { return tx; }
    }
    /* Grace covers start skew and relative oscillator drift. */
    for (uint32_t i = 0u; i < 1000000u; ++i)
    {
        if (Can_Receive() != TRIAL_OK) { return TRIAL_RX_FAILED; }
        if (ss_kernel_time_now() - begin >= TRIAL_N + 1000u) { return TRIAL_OK; }
    }
    return TRIAL_CLOCK;
}

void Link_Run(void)
{
    s_mailbox_report.magic = UINT32_C(0x54535230);
    s_mailbox_report.role = ALPHA_ROLE;
    s_mailbox_report.mcr = Can_Read(0u);
    s_mailbox_report.btr = Can_Read(28u);
    s_mailbox_report.error = (uint32_t)Can_Exercise();
    s_mailbox_report.end = ss_kernel_time_now();
    s_mailbox_report.esr = Can_Read(24u);
    __asm__ volatile("dmb" ::: "memory");
    s_mailbox_report.commit = UINT32_C(0x54535231);
    for (;;) { (void)ss_kernel_time_sleep(500u); }
}
