/* Protected F4-B. Single USART2 receiver, interrupt driven. Only the
 * validated reply is sent to the display and returned over external CAN. */
#include "ss_config.h"
#include "relay.h"

#define BRIDGE_OLED 0x3cu
/* 16 MHz Protected O0, 1 kHz tick. Each call advances at most one bus
 * event. Reserve six of this thread's 24 ticks for non-I2C work. */
#define BRIDGE_TIMEOUT 18u
#define BRIDGE_POLLS 96u
#define BRIDGE_PERIOD 40u

static volatile RelayReport s_relay;

static SsResult Bridge_Write(SsBusRequest *request)
{
    SsResult result = ss_driver_i2c_start(SS_DEVICE_I2C2, BRIDGE_OLED, request, BRIDGE_TIMEOUT);
    if (result != SS_OK) { return result; }
    SsDriverPacket data;
    for (uint32_t n = 0u; n < BRIDGE_POLLS; ++n)
    {
        result = ss_driver_bus_poll_try(SS_DEVICE_I2C2, request->generation, &data);
        if (result == SS_OK) { return data.length == 0u ? SS_OK : SS_IO; }
        if (result != SS_WOULD_BLOCK) { return result; }
    }
    result = ss_driver_bus_cancel(SS_DEVICE_I2C2, request->generation);
    return result == SS_OK ? SS_TIMEOUT : result;
}

static RelayResult Bridge_Request(uint32_t round, uint32_t *active)
{
    uint32_t data = 0u;
    const SsResult result = ss_driver_can_receive_try(SS_DEVICE_CAN1, RELAY_REQUEST_ID, &data);
    if (result == SS_WOULD_BLOCK) { return RELAY_OK; }
    if (result != SS_OK) { return RELAY_CAN_READ; }
    const uint8_t code = Relay_Encode(round);
    if (data != Relay_Frame(round, code)) { return RELAY_REQUEST; }
    const uint32_t tx = round == 1u ? RELAY_SYNC_1 : code;
    if (ss_driver_uart_send_try(SS_DEVICE_USART2, tx) != SS_OK) { return RELAY_UART_TX; }
    *active = round == 1u ? RELAY_SYNC_1 : round;
    return RELAY_OK;
}

static RelayResult Bridge_Reply(uint32_t *active)
{
    if (*active == RELAY_SYNC_1 || *active == RELAY_SYNC_2)
    {
        const uint32_t tx = *active == RELAY_SYNC_1 ? RELAY_SYNC_2 : Relay_Encode(1u);
        if (ss_driver_uart_send_try(SS_DEVICE_USART2, tx) != SS_OK) { return RELAY_UART_TX; }
        *active = *active == RELAY_SYNC_1 ? RELAY_SYNC_2 : 1u;
        return RELAY_OK;
    }
    SsDriverPacket data;
    const SsResult result = ss_driver_uart_read_try(SS_DEVICE_USART2, &data);
    if (result == SS_WOULD_BLOCK) { return RELAY_OK; }
    if (result != SS_OK) { return RELAY_UART_RX; }
    const uint8_t code = Relay_Echo(Relay_Encode(*active));
    if (data.length != 1u || data.data[0] != code) { return RELAY_BYTE; }
    Relay_Accept(&s_relay, *active);
    SsBusRequest display = { .tx_length = 3u, .data = {0x40u, code, (uint8_t)~code} };
    if (Bridge_Write(&display) != SS_OK) { return RELAY_DISPLAY_WRITE; }
    ++s_relay.auxiliary;
    if (ss_driver_can_send(SS_DEVICE_CAN1, RELAY_REPLY_ID, Relay_Frame(*active, code)) != SS_OK)
    {
        return RELAY_CAN_SEND;
    }
    ++s_relay.sent;
    *active = 0u;
    return RELAY_OK;
}

static RelayResult Bridge_OpenDisplay(void)
{
    /* Issue the same command stream, split only at command boundaries.
     * Each setup write has a separate 40-tick job. */
    SsBusRequest setup = { .tx_length = 9u, .data = {0u, 0xaeu, 0x20u, 2u, 0xb0u, 0u,
                           0x10u, 0x81u, 1u} };
    SsBusRequest enable = { .tx_length = 5u, .data = {0u, 0x8du, 0x14u, 0xa4u, 0xafu} };
    if (Bridge_Write(&setup) != SS_OK) { return RELAY_DISPLAY_START; }
    if (ss_kernel_job_complete() != SS_OK) { return RELAY_JOB; }
    if (Bridge_Write(&enable) != SS_OK) { return RELAY_DISPLAY_START; }
    return ss_kernel_job_complete() == SS_OK ? RELAY_OK : RELAY_JOB;
}

static RelayResult Bridge_Budget(void)
{
    SsBudget budget;
    if (ss_kernel_thread_budget(&budget) != SS_OK) { return RELAY_JOB; }
    s_relay.missed = budget.missed_deadlines;
    if (s_relay.missed || budget.app_exhaustions || budget.thread_exhaustions) { return RELAY_LATE; }
    return RELAY_OK;
}

static RelayResult Bridge_Exchange(void)
{
    const SsTick start = ss_kernel_time_now();
    uint32_t active = 0u;
    for (uint32_t i = 0u; i < (RELAY_WAIT_TICKS + RELAY_GAP_TICKS * RELAY_ROUNDS) / BRIDGE_PERIOD; ++i)
    {
        const RelayResult budget = Bridge_Budget();
        if (budget != RELAY_OK) { return budget; }
        const SsTick age = ss_kernel_time_now() - (s_relay.received ? s_relay.last : start);
        if (age >= (s_relay.received ? RELAY_GAP_TICKS : RELAY_WAIT_TICKS)) { return RELAY_WAIT; }
        const RelayResult r = active ? Bridge_Reply(&active) : Bridge_Request(s_relay.received + 1u, &active);
        if (r != RELAY_OK || s_relay.sent == RELAY_ROUNDS) { return r; }
        if (ss_kernel_job_complete() != SS_OK) { return RELAY_JOB; }
    }
    return RELAY_WAIT;
}

void Bridge_Run(void)
{
    s_relay.magic = RELAY_BEGIN;
    /* Dim page 0, two columns per round. Acknowledgments do not prove luminance. */
    SsBusRequest off = { .tx_length = 2u, .data = {0u, 0xaeu} };
    RelayResult result = Bridge_OpenDisplay();
    if (result == RELAY_OK) { result = Bridge_Exchange(); }
    if (ss_kernel_job_complete() != SS_OK && result == RELAY_OK) { result = RELAY_JOB; }
    const SsResult stop = Bridge_Write(&off);
    if (result == RELAY_OK && stop != SS_OK) { result = RELAY_DISPLAY_STOP; }
    if (result == RELAY_OK) { result = Bridge_Budget(); }
    Relay_Commit(&s_relay, result);
    for (;;) { (void)ss_kernel_job_complete(); }
}
