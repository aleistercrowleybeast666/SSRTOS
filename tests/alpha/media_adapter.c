/* Host mock. No register access, DMA or filesystem. */
#include "ss_services.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

#ifdef SS_STORAGE_CONTROLLER_QUADSPI
#define BLOCK 32u
#define BASE (7u * 4096u)
#define POLL_LIMIT 1u
#else
#define BLOCK 512u
#define BASE 7u
#define POLL_LIMIT 8u
#endif

static uint8_t s_medium[BLOCK];
static uint8_t s_buffer[BLOCK];
static uint32_t s_count, s_active;
static SsResult s_stop;
static uint32_t s_bad;
static SsResult s_inject;
static uint32_t s_override;
static uint32_t s_polls;
static uint32_t s_expected;
static uint8_t *s_expectedBuffer;

static void Media_InjectNext(SsResult result)
{
    s_inject = result;
    s_override = result == SS_WOULD_BLOCK ? POLL_LIMIT : 1u;
}

uint8_t *ss_service_store_buffer(void) { return s_buffer; }

SsResult ss_driver_media_try(SsId device, uint32_t code, uint32_t address, uint8_t *block)
{
    assert(device == 9u && address == BASE);
    if (s_expected != 0u)
    {
        assert(s_expected == code && s_expectedBuffer == block);
        s_expected = 0u;
        s_expectedBuffer = NULL;
        return SS_WOULD_BLOCK;
    }
    assert((code & 255u) == SS_MEDIA_READ || (code & 255u) == SS_MEDIA_PROGRAM);
    if ((code & SS_MEDIA_POLL) != 0u) { ++s_polls; }
    if (s_override != 0u)
    {
        const SsResult forced = s_inject;
        --s_override;
        if (forced != SS_WOULD_BLOCK) { s_active = 0u; }
        return forced;
    }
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

static void Media_CheckBounds(SsStorageOp initial)
{
    SsMediaExtent extents[] = {{7u, 1u}, {8u, 1u}};
    SsMediaVolume volume = {extents, 2u};
    uint8_t output[SS_STORAGE_BYTES] = {0};
    SsStorageOp op = initial;
    assert(ss_service_media_step(NULL, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, NULL, output) == SS_STORAGE_INVALID);
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, NULL) == SS_STORAGE_INVALID);
    assert(ss_service_media_step(&volume, SS_STORAGE_ABORT, &op, output) == SS_STORAGE_STATE);
    assert(ss_service_media_step(&volume, SS_STORAGE_POLL, &op, output) == SS_STORAGE_STATE);
    assert(ss_service_media_step(&volume, (SsStoragePhase)4, &op, output) == SS_STORAGE_STATE);
    volume.files = NULL;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    volume.files = extents;
    volume.count = 0u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    volume.count = 33u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    volume.count = 2u;
    op.file = 2u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    op.file = 0u;
    op.length = 0u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    op.length = 33u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    op = initial;
    op.offset = UINT32_MAX - 3u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    op.offset = 4096u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_NO_SPACE);
    op = initial;
    op.action = 17u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_DENIED);
    op = initial;
    extents[1].count = 0u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
    extents[1].count = 1u;
    extents[0].count = 2u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_DENIED);
#ifdef SS_STORAGE_CONTROLLER_QUADSPI
    extents[0].first = 2048u;
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_INVALID);
#endif
    extents[0] = (SsMediaExtent){7u, 1u};
    extents[1] = (SsMediaExtent){6u, 1u};
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_WAIT);
    assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_STATE);
    const uint32_t start = s_polls;
    Media_InjectNext(SS_WOULD_BLOCK);
    assert(ss_service_media_step(&volume, SS_STORAGE_POLL, &op, output) == SS_STORAGE_WAIT);
    assert(s_polls - start == POLL_LIMIT && s_override == 0u && s_active == SS_MEDIA_READ);
    Media_InjectNext(SS_TIMEOUT);
    assert(ss_service_media_step(&volume, SS_STORAGE_POLL, &op, output) == SS_STORAGE_TIMEOUT);
    assert(s_polls - start == POLL_LIMIT + 1u && s_active == 0u);
    for (uint32_t waits = 0u; waits < POLL_LIMIT; ++waits)
    {
        const uint32_t before = s_polls;
        assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == SS_STORAGE_WAIT);
        s_inject = SS_WOULD_BLOCK;
        s_override = waits;
        assert(ss_service_media_step(&volume, SS_STORAGE_POLL, &op, output) == SS_STORAGE_OK);
        assert(s_polls - before == waits + 1u && s_active == 0u && s_override == 0u);
    }
    const SsResult codes[] = {SS_DENIED, SS_FULL, SS_FAULT, SS_UNSUPPORTED, SS_INVALID, SS_BUSY, SS_IO, SS_OK};
    const SsStorageResult expected[] = {SS_STORAGE_DENIED, SS_STORAGE_NO_SPACE, SS_STORAGE_QUARANTINED,
        SS_STORAGE_OFFLINE, SS_STORAGE_INVALID, SS_STORAGE_BUSY, SS_STORAGE_IO, SS_STORAGE_IO};
    for (uint32_t i = 0u; i < sizeof(codes) / sizeof(codes[0]); ++i)
    {
        Media_InjectNext(codes[i]);
        assert(ss_service_media_step(&volume, SS_STORAGE_BEGIN, &op, output) == expected[i]);
        assert(s_active == 0u && s_count == 0u);
    }
}

#if SS_STORAGE_WRITABLE
static void Media_CheckWriteRace(SsMediaVolume *volume, const SsStorageOp *op)
{
    uint8_t output[SS_STORAGE_BYTES] = {0};
    for (uint32_t n = 2u; n <= 5u; ++n)
    {
        assert(ss_service_media_step(volume, SS_STORAGE_BEGIN, op, output) == SS_STORAGE_WAIT);
        for (uint32_t k = 0u; k < (n == 5u ? 2u : n); ++k)
        {
            assert(ss_service_media_step(volume, SS_STORAGE_POLL, op, output) == SS_STORAGE_WAIT);
        }
        if (n == 5u)
        {
            Media_InjectNext(SS_WOULD_BLOCK);
            assert(ss_service_media_step(volume, SS_STORAGE_POLL, op, output) == SS_STORAGE_WAIT);
            Media_InjectNext(SS_FAULT);
            assert(ss_service_media_step(volume, SS_STORAGE_POLL, op, output) == SS_STORAGE_QUARANTINED);
        }
        else
        {
            /* Only confirmed cancellation of an active operation can return OK. */
            assert(ss_service_media_step(volume, SS_STORAGE_ABORT, op, output) ==
                   (n == 2u ? SS_STORAGE_OK : SS_STORAGE_STATE));
        }
        assert(s_active == 0u);
    }
}
#endif

static void Media_CheckNorInterface(void)
{
    uint8_t block[32] = { 0u };
#ifdef SS_STORAGE_CONTROLLER_QUADSPI
    assert(ss_driver_nor_try(8u, SS_MEDIA_READ, BASE, NULL, 0u) == SS_DENIED);
    assert(ss_driver_nor_try(9u, SS_MEDIA_READ, BASE + 1u, NULL, 0u) == SS_INVALID);
    assert(ss_driver_nor_try(9u, SS_MEDIA_ERASE, BASE + 32u, NULL, 0u) == SS_INVALID);
    assert(ss_driver_nor_try(9u, SS_MEDIA_READ, BASE, block, 0u) == SS_INVALID);
    assert(ss_driver_nor_try(9u, SS_MEDIA_READ | SS_MEDIA_POLL, BASE, block, 31u) == SS_INVALID);
    assert(ss_driver_nor_try(9u, SS_MEDIA_READ | SS_MEDIA_POLL, BASE, block, 512u) == SS_INVALID);
    assert(ss_driver_nor_try(9u, SS_MEDIA_PROGRAM, BASE, NULL, 32u) == SS_INVALID);
    assert(ss_driver_nor_try(9u, SS_MEDIA_READ | UINT32_C(768), BASE, NULL, 0u) == SS_INVALID);
    assert(ss_driver_nor_try(9u, UINT32_C(4), BASE, NULL, 0u) == SS_INVALID);
    for (uint32_t action = SS_MEDIA_READ; action <= SS_MEDIA_ERASE; ++action)
    {
        for (uint32_t phase = 0u; phase <= SS_MEDIA_CANCEL; phase += SS_MEDIA_POLL)
        {
            const uint32_t code = phase | action;
            uint8_t *data = (code == SS_MEDIA_PROGRAM ||
                code == (SS_MEDIA_POLL | SS_MEDIA_READ)) ? block : NULL;
            const uint32_t count = data == NULL ? 0u : 32u;
            if (SS_STORAGE_WRITABLE == 0u && action != SS_MEDIA_READ)
            {
                assert(ss_driver_nor_try(9u, code, BASE, data, count) == SS_DENIED);
                continue;
            }
            s_expectedBuffer = data;
            s_expected = code;
            assert(ss_driver_nor_try(9u, code, BASE, data, count) == SS_WOULD_BLOCK);
            assert(s_expected == 0u && s_expectedBuffer == NULL);
        }
    }
#else
    assert(ss_driver_nor_try(9u, SS_MEDIA_READ | SS_MEDIA_POLL, BASE, block, 32u) == SS_UNSUPPORTED);
#endif
}

static void Media_CheckCardInterface(void)
{
#ifdef SS_STORAGE_CONTROLLER_QUADSPI
    assert(ss_driver_card_try(9u, SS_MEDIA_READ, BASE, 1u, NULL) == SS_UNSUPPORTED);
#else
    uint8_t block[2048] = { 0u };
    assert(ss_driver_card_try(8u, SS_MEDIA_READ, BASE, 1u, NULL) == SS_DENIED);
    assert(ss_driver_card_try(9u, SS_MEDIA_READ, BASE, 0u, NULL) == SS_INVALID);
    assert(ss_driver_card_try(9u, SS_MEDIA_READ, BASE, 5u, NULL) == SS_INVALID);
    assert(ss_driver_card_try(9u, SS_MEDIA_READ, UINT32_MAX, 2u, NULL) == SS_INVALID);
    assert(ss_driver_card_try(9u, SS_MEDIA_ERASE, BASE, 1u, NULL) == SS_INVALID);
    assert(ss_driver_card_try(9u, SS_MEDIA_READ | UINT32_C(768), BASE, 1u, NULL) == SS_INVALID);
    assert(ss_driver_card_try(9u, SS_MEDIA_READ, BASE, 1u, block) == SS_INVALID);
    assert(ss_driver_card_try(9u, SS_MEDIA_PROGRAM, BASE, 1u, NULL) == SS_INVALID);
    assert(ss_driver_card_try(9u, SS_MEDIA_READ | SS_MEDIA_POLL, BASE, 1u, NULL) == SS_INVALID);
#ifdef SS_STORAGE_CARD_MAX_BLOCKS
    const uint32_t limit = SS_STORAGE_CARD_MAX_BLOCKS;
#else
    const uint32_t limit = 1u;
#endif
    for (uint32_t count = 1u; count <= limit; ++count)
    {
        for (uint32_t action = SS_MEDIA_READ; action <= SS_MEDIA_PROGRAM; ++action)
        {
            for (uint32_t phase = 0u; phase <= SS_MEDIA_CANCEL; phase += SS_MEDIA_POLL)
            {
                const uint32_t code = phase | action;
                uint8_t *data = (code == SS_MEDIA_PROGRAM ||
                    code == (SS_MEDIA_POLL | SS_MEDIA_READ)) ? block : NULL;
                s_expectedBuffer = data;
                s_expected = code | ((count - 1u) << 16u);
                assert(ss_driver_card_try(9u, code, BASE, count, data) == SS_WOULD_BLOCK);
                assert(s_expected == 0u && s_expectedBuffer == NULL);
            }
        }
    }
#endif
}

int main(void)
{
    Media_CheckCardInterface();
    Media_CheckNorInterface();
    SsMediaExtent files[2] = {{.first = 7u, .count = 1u}, {.first = 7u, .count = 3u}};
    SsMediaVolume volume = {.files = files, .count = 2u};
    SsStorageOp op = {.action = SS_STORAGE_READ, .file = 0u, .offset = 7u, .length = 4u,
                      .data = {1u, 2u, 3u, 4u}};
    uint8_t output[32] = {0};
    Media_CheckBounds(op);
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
    s_bad = 0u;
    Media_CheckWriteRace(&volume, &op);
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
