/* Test image only. One role per build. No external memory program/erase operation. */
#include "ss_config.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include "link_role.h"

typedef struct
{
    uint32_t magic;
    uint32_t role;
    uint32_t failure;
    uint32_t rounds;
    uint32_t bytes;
    uint32_t digest;
    uint32_t first;
    uint32_t last;
    uint32_t started;
    uint32_t finished;
    uint32_t commit;
} LinkReport;

static volatile LinkReport s_link_report;

static _Noreturn void Link_Finish(uint32_t failure)
{
    s_link_report.finished = ss_kernel_time_now();
    s_link_report.failure = failure;
    s_link_report.commit = UINT32_C(0x43544d54);
    for (;;) { (void)ss_kernel_time_sleep(500u); }
}

static uint32_t Link_Mix(uint32_t state, uint32_t value)
{
    return (state ^ value) * UINT32_C(16777619);
}

static void Link_Accept(uint32_t value, uint32_t bytes)
{
    if (s_link_report.rounds == 0u) { s_link_report.first = value; }
    s_link_report.last = value;
    s_link_report.digest = Link_Mix(s_link_report.digest, value);
    s_link_report.bytes += bytes;
    ++s_link_report.rounds;
}

#if ALPHA_ROLE == 1 || ALPHA_ROLE == 2
/* Independent classical CAN endpoints. The first transmission is always the F407. */
static void Can_Send(uint32_t id, uint32_t value)
{
    const SsTick start = ss_kernel_time_now();
    do
    {
        const SsResult r = ss_driver_can_send(LINK_DEVICE, id, value);
        if (r == SS_OK) { return; }
        if (r != SS_WOULD_BLOCK) { Link_Finish(11u); }
        (void)ss_kernel_time_sleep(1u);
    } while (ss_kernel_time_now() - start < 50u);
    Link_Finish(12u);
}

static void Can_Expect(uint32_t id, uint32_t value, SsTick timeout)
{
    const SsTick start = ss_kernel_time_now();
    do
    {
        uint32_t received = 0u;
        const SsResult r = ss_driver_can_receive_try(LINK_DEVICE, id, &received);
        if (r == SS_OK)
        {
            if (received != value) { Link_Finish(13u); }
            return;
        }
        if (r != SS_WOULD_BLOCK) { Link_Finish(14u); }
        (void)ss_kernel_time_sleep(1u);
    } while (ss_kernel_time_now() - start < timeout);
    Link_Finish(15u);
}

static void Link_Exercise(void)
{
    uint32_t word;
    if (ss_driver_can_send(LINK_DEVICE, 0x125u, 0u) != SS_DENIED ||
        ss_driver_can_receive_try(LINK_DEVICE, 0x125u, &word) != SS_DENIED)
    {
        Link_Finish(10u);
    }
    for (uint32_t i = 1u; i <= 128u; ++i)
    {
        const uint32_t request = i * UINT32_C(0x9e3779b9);
        const uint32_t response = request ^ UINT32_C(0x1b74c52e);
#if ALPHA_ROLE == 1
        Can_Send(0x123u, request);
        Can_Expect(0x124u, response, 80u);
#else
        Can_Expect(0x123u, request, i == 1u ? 240000u : 80u);
        Can_Send(0x124u, response);
#endif
        Link_Accept(response, 4u);
    }
}

#elif ALPHA_ROLE == 3 || ALPHA_ROLE == 4
static uint8_t Serial_Byte(uint32_t offset)
{
    return (uint8_t)(0x53u + offset * 71u + (offset >> 8u) * 13u);
}

static void Serial_Send(uint8_t value)
{
    const SsTick start = ss_kernel_time_now();
    do
    {
        const SsResult r = ss_driver_uart_send_try(LINK_DEVICE, value);
        if (r == SS_OK) { return; }
        if (r != SS_WOULD_BLOCK) { Link_Finish(21u); }
    } while (ss_kernel_time_now() - start < 20u);
    Link_Finish(22u);
}

static void Link_Exercise(void)
{
    const SsTick begin = ss_kernel_time_now();
#if ALPHA_ROLE == 3
    SsTick active = begin;
    while (s_link_report.rounds < 8192u)
    {
        SsDriverPacket packet;
        const SsResult r = ss_driver_uart_read_try(LINK_DEVICE, &packet);
        if (r == SS_OK)
        {
            if (packet.length == 0u || packet.length > sizeof(packet.data) ||
                packet.length > 8192u - s_link_report.rounds) { Link_Finish(23u); }
            for (uint32_t i = 0u; i < packet.length; ++i)
            {
                if (packet.data[i] != Serial_Byte(s_link_report.rounds)) { Link_Finish(24u); }
                Link_Accept(packet.data[i], 1u);
            }
            active = ss_kernel_time_now();
        }
        else if (r == SS_WOULD_BLOCK)
        {
            (void)ss_kernel_time_sleep(1u);
        }
        else { Link_Finish(25u); }
        if (ss_kernel_time_now() - active > (s_link_report.rounds == 0u ? 240000u : 1000u) ||
            ss_kernel_time_now() - begin > 250000u) { Link_Finish(26u); }
    }
    Serial_Send(0x06u);
#else
    for (uint32_t i = 0u; i < 8192u; ++i)
    {
        const uint8_t value = Serial_Byte(i);
        Serial_Send(value);
        Link_Accept(value, 1u);
    }
    do
    {
        uint32_t ack;
        const SsResult r = ss_driver_uart_receive_try(LINK_DEVICE, &ack);
        if (r == SS_OK)
        {
            if (ack != 0x06u) { Link_Finish(27u); }
            return;
        }
        if (r != SS_WOULD_BLOCK) { Link_Finish(28u); }
        (void)ss_kernel_time_sleep(1u);
    } while (ss_kernel_time_now() - begin < 5000u);
    Link_Finish(29u);
#endif
}

#elif ALPHA_ROLE == 5 || ALPHA_ROLE == 6
static void Link_Exercise(void)
{
    for (uint32_t n = 0u; n < 32u; ++n)
    {
#if ALPHA_ROLE == 5
        SsBusRequest req = { .tx_length = 4u, .rx_length = 4u, .data = {0x9fu, 0xffu, 0xffu, 0xffu} };
        SsResult status = ss_driver_spi_start(LINK_DEVICE, 0u, &req, 50u);
#else
        SsBusRequest req = { .tx_length = 1u, .rx_length = 2u, .data = {0x00u} };
        SsResult status = ss_driver_i2c_start(LINK_DEVICE, 0x48u, &req, 50u);
#endif
        if (status != SS_OK) { Link_Finish(31u); }
        SsDriverPacket reply;
        const SsTick start = ss_kernel_time_now();
        do
        {
            status = ss_driver_bus_poll_try(LINK_DEVICE, req.generation, &reply);
            if (status != SS_WOULD_BLOCK) { break; }
            (void)ss_kernel_thread_yield();
        } while (ss_kernel_time_now() - start < 55u);
        if (status == SS_WOULD_BLOCK)
        {
            const SsResult cancel = ss_driver_bus_cancel(LINK_DEVICE, req.generation);
            Link_Finish(cancel == SS_OK ? 32u : 33u);
        }
        if (status != SS_OK || reply.length != req.rx_length) { Link_Finish(34u); }
#if ALPHA_ROLE == 5
        const uint32_t id = ((uint32_t)reply.data[1] << 16) |
                            ((uint32_t)reply.data[2] << 8) | reply.data[3];
        if (id == 0u || id == 0xffffffu || (n && id != s_link_report.first)) { Link_Finish(35u); }
        Link_Accept(id, 4u);
#else
        Link_Accept(((uint32_t)reply.data[0] << 8) | reply.data[1], 2u);
#endif
        (void)ss_kernel_time_sleep(4u);
    }
}

#elif ALPHA_ROLE == 7
static void Link_Exercise(void)
{
    uint8_t block[512];
    if (ss_driver_sd_read_try(LINK_DEVICE, 1u, block) != SS_DENIED) { Link_Finish(41u); }
    for (uint32_t n = 0u; n < 8u; ++n)
    {
        const SsTick start = ss_kernel_time_now();
        SsResult status;
        do
        {
            status = ss_driver_sd_read_try(LINK_DEVICE, 0u, block);
            if (status != SS_WOULD_BLOCK) { break; }
            (void)ss_kernel_thread_yield();
        } while (ss_kernel_time_now() - start < 3000u);
        if (status != SS_OK) { Link_Finish(42u); }
        uint32_t digest = UINT32_C(2166136261);
        for (uint32_t i = 0u; i < sizeof(block); ++i) { digest = Link_Mix(digest, block[i]); }
        if (n != 0u && digest != s_link_report.first) { Link_Finish(43u); }
        Link_Accept(digest, sizeof(block));
        (void)ss_kernel_time_sleep(10u);
    }
}
#else
#error Unsupported test role
#endif

void Link_Run(void)
{
    s_link_report.magic = UINT32_C(0x414c4e4b);
    s_link_report.role = ALPHA_ROLE;
    s_link_report.digest = UINT32_C(2166136261);
    s_link_report.started = ss_kernel_time_now();
    Link_Exercise();
    Link_Finish(0u);
}
