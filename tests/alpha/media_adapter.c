/* Host mock. No register access, DMA or filesystem. */
#include "ss_services.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

#ifdef SS_STORAGE_CONTROLLER_QUADSPI
#define BLOCK 32u
#define BASE (7u * 4096u)
#else
#define BLOCK 512u
#define BASE 7u
#endif

static uint8_t s_medium[BLOCK];
static uint8_t s_buffer[BLOCK];
static uint32_t s_count, s_active;
static SsResult s_stop;
static uint32_t s_bad;

uint8_t *ss_service_store_buffer(void) { return s_buffer; }

SsResult ss_driver_media_try(SsId device, uint32_t code, uint32_t address, uint8_t *block)
{
    assert(device == 9u && address == BASE);
    assert((code & 255u) == SS_MEDIA_READ || (code & 255u) == SS_MEDIA_PROGRAM);
    if (code & SS_MEDIA_CANCEL)
    {
        assert(block == NULL && s_active != 0u);
        s_active = 0u;
        return s_stop;
    }
    if (code & SS_MEDIA_POLL)
    {
        assert(s_active == (code & 255u));
        if (s_active == SS_MEDIA_READ)
        {
            memcpy(block, s_medium, BLOCK);
            block[BLOCK - 1u] ^= (uint8_t)s_bad;
        }
        else { assert(block == NULL); }
        s_active = 0u;
        return SS_OK;
    }
    assert(s_active == 0u);
    if (code == SS_MEDIA_PROGRAM)
    {
        assert(SS_STORAGE_WRITABLE == 1u);
        ++s_count;
        memcpy(s_medium, block, BLOCK);
    }
    else { assert(block == NULL); }
    s_active = code;
    return SS_WOULD_BLOCK;
}

int main(void)
{
    SsMediaExtent files[2] = {{.first = 7u, .count = 1u}, {.first = 7u, .count = 3u}};
    SsMediaVolume volume = {.files = files, .count = 2u};
    SsStorageOp op = {.action = SS_STORAGE_READ, .file = 0u, .offset = 7u, .length = 4u,
                      .data = {1u, 2u, 3u, 4u}};
    uint8_t output[32] = {0};
    memset(s_medium, 0xff, BLOCK);
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_DENIED);
    files[1].first = UINT32_MAX;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    files[1].first = 8u;
    op.offset = BLOCK - 1u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    op.offset = 7u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_WAIT);
    assert(ss_service_media_step(&volume, SS_STORAGE_ABORT, &op, output) == SS_STORAGE_OK);
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_WAIT);
    op.length = UINT32_MAX;
    assert(ss_service_media_step(&volume, SS_STORAGE_POLL, &op, output) == SS_STORAGE_OK);
    assert(output[0] == 255u && output[4] == 0u);
    op.length = 4u;
    op.action = SS_STORAGE_WRITE;
#if SS_STORAGE_WRITABLE
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_WAIT);
    assert(ss_service_media_step(&volume, SS_STORAGE_POLL, &op, output) == SS_STORAGE_WAIT);
    assert(ss_service_media_step(&volume, SS_STORAGE_ABORT, &op, output) == SS_STORAGE_OK);
    assert(!s_count && !s_active);
    for (uint32_t n = 0u; n < 2u; ++n)
    {
        op.data[0] = (uint8_t)(16u + n);
        assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_WAIT);
        for (uint32_t k = 0u; k < 4u; ++k)
        {
            assert(ss_service_media_step(&volume, SS_STORAGE_POLL, &op, output) == SS_STORAGE_WAIT);
        }
        s_bad = n;
        assert(ss_service_media_step(&volume, SS_STORAGE_POLL, &op, output) ==
            (n == 0u ? SS_STORAGE_OK : SS_STORAGE_IO));
        assert(s_count == n + 1u && !memcmp(s_medium + 7u, op.data, 4u));
        assert(s_medium[6] == 255u && s_medium[11] == 255u);
    }
#else
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_DENIED);
    assert(!s_count);
#endif
    s_stop = SS_FAULT;
    op.action = SS_STORAGE_READ;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_WAIT);
    assert(ss_service_media_step(&volume, SS_STORAGE_ABORT, &op, output) == SS_STORAGE_QUARANTINED);
    printf("PASS media extent, readback, cancel block=%u writable=%u\n", BLOCK, SS_STORAGE_WRITABLE);
    return 0;
}
