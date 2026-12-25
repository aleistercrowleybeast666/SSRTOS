/* Host-only protocol checks. No MMIO, device access or target scheduling. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ss_config.h"
#include "relay.h"

static void Peer_Init(void);
static SsResult Peer_Send(uint8_t value);
static SsResult Peer_Receive(uint32_t *value);

#include "origin.c"
#include "bridge.c"
#include "peer.c"

typedef enum
{
    HOST_OK, HOST_NOISE, HOST_SYNC, HOST_REQUEST, HOST_BYTE, HOST_RETURN,
    HOST_LENGTH, HOST_DISPLAY, HOST_STUCK, HOST_REPLY, HOST_MISSING,
    HOST_TIMEOUT, HOST_OVERLOAD, HOST_IRQ, HOST_CAN, HOST_FAIL_TX
} HostCase;

static HostCase s_scenario;
static uint32_t s_tick, s_request, s_reply, s_tx, s_rx, s_round, s_active, s_cancelled;
static RelayReport s_origin;
static RelayResult s_status;

SsTick ss_kernel_time_now(void) { return s_tick; }
SsResult ss_kernel_time_sleep(SsTick ticks) { s_tick += ticks; return SS_OK; }
SsResult ss_kernel_job_complete(void) { s_tick += BRIDGE_PERIOD; return SS_OK; }

SsResult ss_kernel_thread_budget(SsBudget *budget)
{
    *budget = (SsBudget){.missed_deadlines = s_scenario == HOST_OVERLOAD ? 1u : 0u};
    return SS_OK;
}

SsResult ss_driver_can_send(SsId id, uint32_t frame, uint32_t data)
{
    assert(id == SS_DEVICE_CAN1);
    if (frame == RELAY_REQUEST_ID)
    {
        s_request = data ^ (s_scenario == HOST_REQUEST ? 1u : 0u);
        return s_scenario == HOST_CAN ? SS_WOULD_BLOCK : SS_OK;
    }
    assert(frame == RELAY_REPLY_ID);
    s_reply = data ^ (s_scenario == HOST_REPLY ? 1u : 0u);
    return SS_OK;
}

SsResult ss_driver_can_receive_try(SsId id, uint32_t frame, uint32_t *data)
{
    assert(id == SS_DEVICE_CAN1 && (frame == RELAY_REQUEST_ID || frame == RELAY_REPLY_ID));
    if (frame == RELAY_REPLY_ID && s_scenario == HOST_MISSING) { return SS_WOULD_BLOCK; }
    *data = frame == RELAY_REQUEST_ID ? s_request : s_reply;
    return SS_OK;
}

SsResult ss_driver_uart_send_try(SsId id, uint32_t value)
{
    assert(id == SS_DEVICE_USART2 && value < 256u);
    s_tx = value;
    return s_scenario == HOST_FAIL_TX ? SS_IO : SS_OK;
}

SsResult ss_driver_uart_read_try(SsId id, SsDriverPacket *packet)
{
    assert(id == SS_DEVICE_USART2);
    packet->length = s_scenario == HOST_LENGTH ? 2u : 1u;
    packet->data[0] = (uint8_t)(s_rx ^ (s_scenario == HOST_RETURN ? 1u : 0u));
    return s_scenario == HOST_IRQ ? SS_OVERFLOW : SS_OK;
}

SsResult ss_driver_i2c_start(SsId id, uint32_t address, SsBusRequest *request, SsTick timeout)
{
    assert(id == SS_DEVICE_I2C2 && address == BRIDGE_OLED && timeout == BRIDGE_TIMEOUT);
    if (!s_round)
    {
        const uint8_t setup[] = {0u, 0xaeu, 0x20u, 2u, 0xb0u, 0u, 0x10u, 0x81u, 1u};
        const uint8_t on[] = {0u, 0x8du, 0x14u, 0xa4u, 0xafu};
        assert(s_tick == 0u || s_tick == BRIDGE_PERIOD);
        assert(request->tx_length == (s_tick ? sizeof(on) : sizeof(setup)));
        assert(memcmp(request->data, s_tick ? on : setup, request->tx_length) == 0);
    }
    else
    {
        assert(request->tx_length == 3u && request->data[0] == 0x40u && request->data[1] == s_rx);
        assert((uint32_t)request->data[1] + request->data[2] == 255u);
    }
    request->generation = s_round;
    return s_scenario == HOST_DISPLAY ? SS_IO : SS_OK;
}

SsResult ss_driver_bus_poll_try(SsId id, uint32_t generation, SsDriverPacket *packet)
{
    assert(id == SS_DEVICE_I2C2 && generation == s_round);
    packet->length = 0u;
    return s_scenario == HOST_STUCK ? SS_WOULD_BLOCK : SS_OK;
}

SsResult ss_driver_bus_cancel(SsId id, uint32_t generation)
{
    assert(id == SS_DEVICE_I2C2 && generation == s_round);
    ++s_cancelled;
    return SS_OK;
}

static void Peer_Init(void) {}

static SsResult Peer_Receive(uint32_t *value)
{
    if (s_scenario == HOST_SYNC) { s_tick += RELAY_WAIT_TICKS; return SS_WOULD_BLOCK; }
    if (s_scenario == HOST_NOISE && s_tick < 2u)
    {
        *value = 0u;
        return s_tick == 0u ? SS_IO : SS_OK;
    }
    if (s_scenario == HOST_TIMEOUT && s_active == RELAY_SYNC_2)
    {
        s_tick += RELAY_GAP_TICKS;
        return SS_WOULD_BLOCK;
    }
    if (s_active == RELAY_SYNC_1 || s_active == RELAY_SYNC_2) { s_status = Bridge_Reply(&s_active); }
    else
    {
        ++s_round;
        s_tick = s_round * 500u;
        s_status = Origin_Exchange(&s_origin, s_round);
        if (s_status == RELAY_OK) { s_status = Bridge_Request(s_round, &s_active); }
    }
    if (s_status != RELAY_OK) { s_tick += RELAY_WAIT_TICKS; return SS_IO; }
    *value = s_tx ^ (s_scenario == HOST_BYTE && s_active == 1u ? 1u : 0u);
    return SS_OK;
}

static SsResult Peer_Send(uint8_t value)
{
    s_rx = value;
    s_status = Bridge_Reply(&s_active);
    return s_status == RELAY_OK ? SS_OK : SS_IO;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    s_scenario = HOST_DISPLAY;
    assert(Bridge_OpenDisplay() == RELAY_DISPLAY_START && !s_tick && !s_cancelled);
    s_scenario = HOST_STUCK;
    assert(Bridge_OpenDisplay() == RELAY_DISPLAY_START && !s_tick && s_cancelled == 1u);
    s_cancelled = 0u;
    s_scenario = HOST_OK;
    assert(Bridge_OpenDisplay() == RELAY_OK && s_tick == 2u * BRIDGE_PERIOD);
    s_tick = 0u;
    s_scenario = (HostCase)strtoul(argv[1], NULL, 10);
    RelayResult result = Peer_Exchange();
    if (result == RELAY_OK)
    {
        s_tick += 500u;
        s_status = Origin_Exchange(&s_origin, RELAY_ROUNDS + 1u);
    }
    if (s_scenario == HOST_OK || s_scenario == HOST_NOISE)
    {
        assert(result == RELAY_OK && s_status == RELAY_OK);
        assert(s_origin.received == RELAY_ROUNDS && s_origin.sent == RELAY_ROUNDS);
        assert(s_bridge.auxiliary == RELAY_ROUNDS && s_peer.auxiliary == (s_scenario == HOST_OK ? 0u : 2u));
        assert(s_origin.digest == s_bridge.digest && s_bridge.digest == s_peer.digest);
    }
    else { assert(result != RELAY_OK || s_status != RELAY_OK); }
    assert(s_cancelled == (s_scenario == HOST_STUCK ? 1u : 0u));
    printf("%u %u %u %u %u\n", (unsigned)s_scenario, (unsigned)result, (unsigned)s_status,
           (unsigned)s_origin.received, (unsigned)s_origin.digest);
    return 0;
}
