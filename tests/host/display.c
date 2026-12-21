/* Exercise the real page writer and inject one lost ACK at each position. */
#include "ssd1306.h"
#include "ss_driver.h"
#include "ss_kernel.h"
#include <assert.h>
#include <stdio.h>

typedef struct
{
    uint32_t count, nack, data, lit;
    uint32_t current, last, waiting;
    SsTick now;
    SsResult sleep_status;
} PanelStub;

static PanelStub s_stub;

SsResult ss_driver_i2c_write(SsId port, uint32_t address, uint32_t control, uint32_t value)
{
    assert(port == 1u && address == 0x3cu && value <= 255u);
    ++s_stub.count;
    if (s_stub.count == s_stub.nack || s_stub.nack == UINT32_MAX) { return SS_IO; }
    if (control == 0x40u)
    {
        assert(!s_stub.current);
        ++s_stub.data;
        if (value != 0u) { ++s_stub.lit; }
    }
    else
    {
        assert(control == 0u);
        if (value == 0xafu)
        {
            assert(!s_stub.current && s_stub.data == 1024u && s_stub.lit == 10u);
            s_stub.current = 1u;
        }
        if (value == 0xaeu) { s_stub.current = 0u; }
        if (s_stub.nack == 0u && s_stub.last == 0x81u) { assert(value == 1u); }
        s_stub.last = value;
    }
    return SS_OK;
}

SsTick ss_kernel_time_now(void) { return s_stub.now; }

SsResult ss_kernel_time_sleep(SsTick ticks)
{
    assert(ticks == 160u && s_stub.current && ++s_stub.waiting == 1u);
    s_stub.now += ticks;
    return s_stub.sleep_status;
}

static void Panel_Check(uint32_t nack, SsResult sleep_status)
{
    Ssd1306Panel panel = {.controller = 1u, .address = 0x3cu, .last_off = SS_STATE};
    s_stub = (PanelStub){.nack = nack, .sleep_status = sleep_status, .now = 100u};
    const SsResult result = Ssd1306_ShowOnce(&panel);
    assert(s_stub.count <= 1064u);
    if (nack == UINT32_MAX)
    {
        assert(result == SS_IO && panel.last_off == SS_IO && s_stub.count == 7u);
        return;
    }
    assert(!s_stub.current && s_stub.last == 0xaeu && panel.last_off == SS_OK);
    if (nack == 0u)
    {
        assert(result == sleep_status && panel.transfers == 1060u);
        assert(panel.opened == 100u && panel.closed == 260u);
    }
    else if (nack <= 1058u)
    {
        assert(result == SS_IO && !s_stub.waiting);
    }
    else { assert(result == SS_OK && s_stub.waiting); }
}

int main(void)
{
    for (uint32_t nack = 0u; nack <= 1060u; ++nack) { Panel_Check(nack, SS_OK); }
    Panel_Check(0u, SS_STATE);
    Panel_Check(UINT32_MAX, SS_OK);
    puts("PASS single low-contrast frame, 1060 lost ACK locations, failed sleep, disconnected panel");
    return 0;
}
