/* SSD1306-compatible 128x64 panel, I2C control 00 for commands or 40 for
 * GDDRAM. No connection to the platform registers from this application. */
#include "ssd1306.h"
#include "ss_driver.h"
#include "ss_kernel.h"

static SsResult Ssd1306_SendByte(Ssd1306Panel *panel, uint32_t control, uint8_t value)
{
    const SsResult result = ss_driver_i2c_write(panel->controller, panel->address, control, value);
    if (result == SS_OK)
    {
        ++panel->transfers;
        if (control == 0x40u)
        {
            ++panel->data_bytes;
            if (value != 0u) { ++panel->nonzero; }
        }
    }
    return result;
}

static SsResult Ssd1306_Prepare(Ssd1306Panel *panel)
{
    /* Set page addressing and low contrast while the panel is asleep.
     * Do not expose old display RAM, not even during a successful boot. */
    static const uint8_t setup[] = {0xaeu, 0x81u, 0x01u, 0x20u, 0x02u, 0xa4u, 0xa6u, 0x8du, 0x14u};
    static const uint8_t text[] = {
        0x46u, 0x49u, 0x49u, 0x49u, 0x31u, 0u,
        0x46u, 0x49u, 0x49u, 0x49u, 0x31u
    };
    for (size_t i = 0u; i < sizeof(setup); ++i)
    {
        const SsResult status = Ssd1306_SendByte(panel, 0u, setup[i]);
        if (status != SS_OK) { return status; }
    }
    for (uint32_t page = 0u; page < 8u; ++page)
    {
        const uint8_t position[] = {(uint8_t)(0xb0u | page), 0u, 0x10u};
        for (size_t k = 0u; k < sizeof(position); ++k)
        {
            const SsResult status = Ssd1306_SendByte(panel, 0u, position[k]);
            if (status != SS_OK) { return status; }
        }
        for (uint32_t x = 0u; x < 128u; ++x)
        {
            uint8_t column = 0u;
            if (page == 2u && x >= 58u && x - 58u < sizeof(text))
            {
                column = text[x - 58u];
            }
            const SsResult status = Ssd1306_SendByte(panel, 0x40u, column);
            if (status != SS_OK) { return status; }
        }
    }
    return SS_OK;
}

static SsResult Ssd1306_Sleep(Ssd1306Panel *panel)
{
    /* Also cover a partially delivered two-byte command. Attempt AE again
     * after any error, bounded even with a missing or unpowered panel. */
    for (unsigned n = 0u; n < 3u; ++n)
    {
        const SsResult first = Ssd1306_SendByte(panel, 0u, 0xaeu);
        const SsResult second = Ssd1306_SendByte(panel, 0u, 0xaeu);
        if (first == SS_OK && second == SS_OK)
        {
            panel->closed = ss_kernel_time_now();
            return SS_OK;
        }
    }
    return SS_IO;
}

SsResult Ssd1306_ShowOnce(Ssd1306Panel *panel)
{
    if (panel == NULL || panel->address != 0x3cu) { return SS_INVALID; }
    SsResult result = Ssd1306_Prepare(panel);
    if (result == SS_OK) { result = Ssd1306_SendByte(panel, 0u, 0xafu); }
    if (result == SS_OK)
    {
        panel->opened = ss_kernel_time_now();
        result = ss_kernel_time_sleep(160u);
    }
    panel->last_off = Ssd1306_Sleep(panel);
    return result == SS_OK ? panel->last_off : result;
}
