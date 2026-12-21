#include "w25q64.h"
#include "quadspi.h"
#include "ss_driver.h"

const uint8_t *Nor_Marker(void)
{
    static const uint8_t pattern[NOR_BLOCK] = {
        'S', 'S', 'R', 'T', 'O', 'S', '-', 'H', '7', '-', '0', '1', 0xa5u, 0x5au, 0x39u, 0xc6u
    };
    return pattern;
}

SsResult Nor_Identify(SsId controller, NorReport *report)
{
    uint32_t word = 0u;
    for (uint32_t i = 0u; i < 3u; ++i)
    {
        const SsResult status = ss_driver_qspi_identify(controller, 0u, &word);
        if (status != SS_OK) { return status; }
        report->jedec = word;
        if (word != UINT32_C(0xef4017)) { return SS_UNSUPPORTED; }
    }
    uint32_t header[4];
    for (uint32_t i = 0u; i < 4u; ++i)
    {
        const SsResult status = ss_driver_qspi_identify(controller, 1u + i, &header[i]);
        if (status != SS_OK) { return status; }
    }
    report->signature = header[0];
    if (header[0] != UINT32_C(0x50444653) || header[1] != UINT32_C(0xff000105) ||
        header[2] != UINT32_C(0x10010500) || header[3] != UINT32_C(0xff000080))
    {
        return SS_UNSUPPORTED;
    }
    /* First two DWORDs of the basic parameter table at SFDP offset 0x80. */
    SsResult status = ss_driver_qspi_identify(controller, 33u, &word);
    if (status != SS_OK) { return status; }
    report->parameter = word;
    status = ss_driver_qspi_identify(controller, 34u, &word);
    if (status != SS_OK) { return status; }
    report->density = word;
    if (word != UINT32_C(0x03ffffff) || (report->parameter & 0xff03u) != 0x2001u)
    {
        return SS_UNSUPPORTED;
    }
    return SS_OK;
}

static SsResult Quad_ReadChunk(uint8_t opcode, uint32_t address, uint8_t *data, uint32_t length)
{
    if ((QUAD_SR & (QUAD_BUSY | QUAD_LEVEL)) != 0u) { return SS_BUSY; }
    if (QUAD_CR != ((63u << 24) | 1u) || QUAD_DCR != ((22u << 16) | (7u << 8)))
    {
        return SS_STATE;
    }
    uint32_t command = QUAD_READ | QUAD_DATA | QUAD_INSTRUCTION | opcode;
    if (opcode == 0x03u)
    {
        if (length != NOR_BLOCK || address < NOR_BASE || address > NOR_BASE + NOR_BYTES - NOR_BLOCK)
        {
            return SS_DENIED;
        }
        command |= QUAD_ADDRESS;
    }
    else if ((opcode != 0x05u && opcode != 0x35u && opcode != 0x15u) || length != 1u)
    {
        return SS_INVALID;
    }
    QUAD_FCR = QUAD_CLEAR;
    QUAD_DLR = length - 1u;
    QUAD_CCR = command;
    if (opcode == 0x03u) { QUAD_AR = address; }
    for (uint32_t n = 0u; n < QUAD_POLLS; ++n)
    {
        const uint32_t state = QUAD_SR;
        if ((state & QUAD_TEF) != 0u) { return SS_IO; }
        if ((state & QUAD_TCF) == 0u) { continue; }
        if ((state & QUAD_LEVEL) != (length << 8)) { return SS_IO; }
        for (uint32_t i = 0u; i < length; ++i) { data[i] = QUAD_DR; }
        for (uint32_t j = 0u; j < QUAD_POLLS; ++j)
        {
            if ((QUAD_SR & (QUAD_BUSY | QUAD_LEVEL)) == 0u)
            {
                QUAD_FCR = QUAD_CLEAR;
                return SS_OK;
            }
        }
        return SS_TIMEOUT;
    }
    return SS_TIMEOUT;
}

SsResult Nor_ReadStatus(NorReport *report)
{
    uint8_t byte = 0u;
    SsResult status = Quad_ReadChunk(0x05u, 0u, &byte, 1u);
    if (status != SS_OK) { return status; }
    report->status1 = byte;
    if ((byte & 1u) != 0u) { return SS_BUSY; }
    status = Quad_ReadChunk(0x35u, 0u, &byte, 1u);
    if (status != SS_OK) { return status; }
    report->status2 = byte;
    status = Quad_ReadChunk(0x15u, 0u, &byte, 1u);
    if (status != SS_OK) { return status; }
    report->status3 = byte;
    return SS_OK;
}

SsResult Nor_InspectSector(uint32_t *state, uint32_t *total)
{
    uint8_t block[NOR_BLOCK];
    uint32_t blank = 1u;
    uint32_t marked = 1u;
    const uint8_t *marker = Nor_Marker();
    for (uint32_t offset = 0u; offset < NOR_BYTES; offset += NOR_BLOCK)
    {
        const SsResult result = Quad_ReadChunk(0x03u, NOR_BASE + offset, block, sizeof(block));
        if (result != SS_OK) { return result; }
        for (uint32_t i = 0u; i < NOR_BLOCK; ++i)
        {
            if (block[i] != 0xffu) { blank = 0u; }
            if (block[i] != (offset == 0u ? marker[i] : 0xffu)) { marked = 0u; }
        }
        *total += NOR_BLOCK;
    }
    *state = blank ? NOR_BLANK : (marked ? NOR_MARKED : NOR_OTHER);
    return SS_OK;
}
