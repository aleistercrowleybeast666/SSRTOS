/* Host only. Include the unmodified endpoint so the report stays private in target builds. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
#include "endpoint.c"

static SsTick s_time;
static unsigned s_case;
static uint32_t s_transaction;

SsTick ss_kernel_time_now(void)
{
    return s_time;
}

SsResult ss_kernel_time_sleep(SsTick dt)
{
    if (s_link_report.commit != 0u)
    {
        assert(dt == 500u);
        printf("%" PRIu32 " %" PRIu32 " %" PRIu32 " %" PRIu32 " %" PRIu32
               " %" PRIu32 " %" PRIu32 " %" PRIu32 " %" PRIu32 " %" PRIu32 " %" PRIu32 "\n",
               s_link_report.magic, s_link_report.role, s_link_report.failure,
               s_link_report.rounds, s_link_report.bytes, s_link_report.digest,
               s_link_report.first, s_link_report.last, s_link_report.started,
               s_link_report.finished, s_link_report.commit);
        exit(0);
    }
    s_time += dt;
    return SS_OK;
}

SsResult ss_kernel_thread_yield(void)
{
    ++s_time;
    return SS_OK;
}

SsResult ss_driver_can_send(SsId id, uint32_t frame, uint32_t data)
{
    assert(id == LINK_DEVICE);
    if (frame == 0x125u) { return SS_DENIED; }
    const uint32_t expected = UINT32_C(2654435769) * (s_link_report.rounds + 1u);
    assert(frame == (ALPHA_ROLE == 1 ? 291u : 292u));
    assert(data == (ALPHA_ROLE == 1 ? expected : expected ^ UINT32_C(0x1b74c52e)));
    return SS_OK;
}

SsResult ss_driver_can_receive_try(SsId id, uint32_t frame, uint32_t *value)
{
    assert(id == LINK_DEVICE);
    if (frame == 0x125u) { return SS_DENIED; }
    if (s_case == 2u) { return SS_WOULD_BLOCK; }
    assert(frame == (ALPHA_ROLE == 2 ? 291u : 292u));
    const uint32_t expected = UINT32_C(2654435769) * (s_link_report.rounds + 1u);
    *value = (ALPHA_ROLE == 2 ? expected : expected ^ UINT32_C(0x1b74c52e)) ^ s_case;
    ++s_time;
    return SS_OK;
}

static uint8_t Serial_Pattern(uint32_t n)
{
    return (uint8_t)(83u + (n % 256u) * 71u + (n / 256u) * 13u);
}

SsResult ss_driver_uart_send_try(SsId id, uint32_t byte)
{
    assert(id == LINK_DEVICE);
    assert(byte == (ALPHA_ROLE == 4 ? Serial_Pattern(s_link_report.rounds) : 6u));
    if (s_link_report.rounds % 12u == 0u) { ++s_time; }
    return SS_OK;
}

SsResult ss_driver_uart_receive_try(SsId id, uint32_t *byte)
{
    assert(id == LINK_DEVICE);
    *byte = 6u ^ s_case;
    return s_case == 2u ? SS_WOULD_BLOCK : SS_OK;
}

SsResult ss_driver_uart_read_try(SsId id, SsDriverPacket *packet)
{
    assert(id == LINK_DEVICE);
    if (s_case == 2u) { return SS_OVERFLOW; }
    uint32_t offset = s_link_report.rounds;
    packet->length = 8192u - offset < 11u ? 8192u - offset : 11u;
    for (uint32_t i = 0; i < packet->length; ++i)
    {
        packet->data[i] = (uint8_t)(Serial_Pattern(offset + i) ^ s_case);
    }
    ++s_time;
    return SS_OK;
}

SsResult ss_driver_spi_start(SsId id, uint32_t cs, SsBusRequest *req, SsTick timeout)
{
    assert(id == LINK_DEVICE && !cs && timeout == 50u);
    assert(req->tx_length == 4u && req->rx_length == 4u && req->data[0] == 159u);
    for (size_t i = 1u; i < 4u; ++i) { assert(req->data[i] == 255u); }
    req->generation = ++s_transaction;
    return SS_OK;
}

SsResult ss_driver_i2c_start(SsId id, uint32_t addr, SsBusRequest *req, SsTick timeout)
{
    assert(id == LINK_DEVICE && addr == 72u && timeout == 50u);
    assert(req->tx_length == 1u && req->rx_length == 2u && req->data[0] == 0u);
    req->generation = ++s_transaction;
    return SS_OK;
}

SsResult ss_driver_bus_poll_try(SsId id, uint32_t generation, SsDriverPacket *packet)
{
    assert(id == LINK_DEVICE && generation == s_transaction);
    if (s_case == 2u) { return SS_WOULD_BLOCK; }
    *packet = (SsDriverPacket){ .length = ALPHA_ROLE == 5 ? 4u : 2u, .data = {0x19u,0xefu,0x40u,0x17u} };
    if (s_case == 1u) { packet->length = 1u; }
    return SS_OK;
}

SsResult ss_driver_bus_cancel(SsId id, uint32_t generation)
{
    assert(id == LINK_DEVICE && generation == s_transaction && s_case == 2u);
    return SS_OK;
}

SsResult ss_driver_sd_read_try(SsId id, uint32_t lba, uint8_t block[512])
{
    assert(id == LINK_DEVICE);
    if (lba) { return SS_DENIED; }
    if (s_case == 2u) { return SS_IO; }
    for (size_t i = 0; i < 512; ++i) { block[i] = (uint8_t)i; }
    if (s_link_report.rounds > 0) { block[0] = (uint8_t)s_case; }
    ++s_time;
    return SS_OK;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    s_case = (unsigned)(argv[1][0] - '0');
    s_time = UINT32_MAX - 45u;
    Link_Run();
    return 1;
}
