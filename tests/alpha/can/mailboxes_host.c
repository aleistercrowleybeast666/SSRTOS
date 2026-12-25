/* Replacement for volatile controller status, clock and peer in host tests
 * only. Deliberately lose simultaneous arbitration on the higher identifier. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
#include <string.h>

static uint32_t Oracle_Register(uint32_t offset);
#include "subject.c"
static uint32_t s_clock, s_ready, s_sent, s_rx, s_step;
static int s_case;

static uint32_t Oracle_Register(uint32_t offset)
{
    switch (offset)
    {
        case 0u: return s_case == 1 ? 0u : 16u;
        case 8u:
            if (s_case == 5) { return 0u; }
            if (s_case == 6) { return UINT32_C(0x04000007); }
            if (s_case == 7 && s_sent == 451u) { return UINT32_C(0x04000009); }
            return UINT32_C(0x04000001) | (ALPHA_ROLE == 2 && s_sent % 401u == 0u ? 4u : 2u);
        case 12u: return s_case == 8 ? 16u : 0u;
        case 24u: return 0u;
        case 28u: return UINT32_C(0x1c0002);
        default: abort();
    }
}

SsTick ss_kernel_time_now(void)
{
    return s_clock / 4u;
}

SsResult ss_kernel_time_sleep(SsTick interval)
{
    if (s_mailbox_report.commit)
    {
        const CanTrial trial = s_mailbox_report;
        uint32_t words[22 + TRIAL_N / 8u];
        _Static_assert(sizeof(trial) == sizeof(words), "CAN report layout");
        memcpy(words, &trial, sizeof(words));
        for (uint32_t i = 0; i < sizeof(words) / sizeof(words[0]); ++i) { printf("%" PRIu32 " ", words[i]); }
        puts("");
        exit(0);
    }
    s_clock += 4u * interval;
    return SS_OK;
}

SsResult ss_driver_can_send(SsId device, uint32_t frame, uint32_t data)
{
    assert(device == SS_DEVICE_CAN1 && frame == TRIAL_TX);
    if (data == TRIAL_START || data == TRIAL_ACK)
    {
        assert(!s_sent && data == (ALPHA_ROLE == 1 ? TRIAL_START : TRIAL_ACK));
        return SS_OK;
    }
    ++s_sent;
    assert(data == ((s_sent << 16) | (s_sent ^ 65535u)));
    if (s_case == 3) { return SS_DENIED; }
    if (s_case == 9 && s_sent == 6u) { return SS_WOULD_BLOCK; }
    return SS_OK;
}

SsResult ss_driver_can_receive_try(SsId device, uint32_t id, uint32_t *value)
{
    assert(device == SS_DEVICE_CAN1 && id == TRIAL_RX);
    if (!s_ready)
    {
        if (s_case == 2) { return SS_WOULD_BLOCK; }
        *value = ALPHA_ROLE == 1 ? TRIAL_ACK : TRIAL_START;
        s_ready = 1u;
        return SS_OK;
    }
    ++s_clock;
    if (s_case == 4) { return SS_FAULT; }
    if (s_rx == s_sent) { return SS_WOULD_BLOCK; }
    ++s_rx;
    if (ALPHA_ROLE == 1 && s_rx % 401u == 0u) { return SS_WOULD_BLOCK; }
    *value = (s_rx << 16) | (s_rx ^ 65535u);
    if (s_case == 10 && s_rx == 8192u) { *value ^= 1u; }
    if (s_case == 11 && s_rx == 40u) { *value = (39u << 16) | (65535u ^ 39u); }
    if (s_case == 12 && s_rx == 13u) { return SS_WOULD_BLOCK; }
    if (s_case == 13 && s_rx == 55u) { *value = ++s_step; }
    return SS_OK;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    s_case = atoi(argv[1]);
    Link_Run();
    return 1;
}
