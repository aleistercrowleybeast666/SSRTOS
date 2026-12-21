/* The same owner callbacks are then exercised through real queues under QEMU. */
#include "media_model.h"
#include "media_internal.h"
#ifdef LFS_NO_MALLOC
#include "lfs.h"
#endif
#include <assert.h>
#include <stdio.h>
#include <string.h>

static SsStorageResult Model_Call(SsMediaNamespace *space, const SsStorageOp *op, uint8_t *output)
{
    return MEDIA_TRANSFER(space, op, output);
}

static void Model_Reject(SsMediaNamespace *space)
{
    uint8_t result[SS_STORAGE_BYTES] = {0};
    SsStorageOp op = {.action = SS_STORAGE_WRITE, .length = 32u};
    char path[14];
    assert(Media_Resolve(space, &op, result, path) == SS_STORAGE_OK);
    assert(strcmp(path, "/SS00FFFE.BIN") == 0);
    op.file = 1u;
    assert(Media_Resolve(space, &op, result, path) == SS_STORAGE_OK);
    assert(strcmp(path, "/SS00FFFF.BIN") == 0);
    op.file = 2u;
    assert(Model_Call(space, &op, result) == SS_STORAGE_NOT_FOUND);
    op.file = 1u;
    op.length = SS_STORAGE_BYTES + 1u;
    assert(Model_Call(space, &op, result) == SS_STORAGE_INVALID);
    op.length = 0u;
    assert(Model_Call(space, &op, result) == SS_STORAGE_INVALID);
    op.length = 1u;
    op.offset = UINT32_MAX;
    assert(Model_Call(space, &op, result) == SS_STORAGE_INVALID);
    op.offset = 1u;
    assert(Model_Call(space, &op, result) == SS_STORAGE_NOT_FOUND);
    op.offset = 0u;
    op.action = SS_STORAGE_READ;
    assert(Model_Call(space, &op, result) == SS_STORAGE_NOT_FOUND);
    SsMediaNamespace ro = *space;
    ro.writable = 0u;
    op.action = SS_STORAGE_WRITE;
    assert(Model_Call(&ro, &op, result) == SS_STORAGE_DENIED);
    op.action = UINT32_MAX;
    assert(Model_Call(space, &op, result) == SS_STORAGE_INVALID);
    op.action = SS_STORAGE_WRITE;
    ro.count = 3u;
    assert(Model_Call(&ro, &op, result) == SS_STORAGE_INVALID);
    assert(Model_Call(NULL, &op, result) == SS_STORAGE_INVALID);
    assert(Model_Call(space, NULL, result) == SS_STORAGE_INVALID);
    assert(Model_Call(space, &op, NULL) == SS_STORAGE_INVALID);
    if (space->volume->littlefs != NULL)
    {
        const uint32_t count = space->volume->cache_bytes;
        --space->volume->cache_bytes;
        assert(Model_Call(space, &op, result) == SS_STORAGE_INVALID);
        space->volume->cache_bytes = count;
#ifdef LFS_NO_MALLOC
        void *original = space->volume->file_cache;
        space->volume->file_cache = (uint8_t *)space->volume->littlefs->cfg->read_buffer + 1u;
        assert(Model_Call(space, &op, result) == SS_STORAGE_INVALID);
        space->volume->file_cache = original;
#endif
    }
}

static void Model_RoundTrip(SsMediaNamespace *space)
{
    uint8_t expected[1024], readback[SS_STORAGE_BYTES];
    SsStorageOp op = {.action = SS_STORAGE_WRITE, .length = SS_STORAGE_BYTES};
    for (uint32_t i = 0u; i < sizeof(expected); ++i) { expected[i] = (uint8_t)(i * 11u + i / 256u); }
    for (op.offset = 0u; op.offset < sizeof(expected); op.offset += SS_STORAGE_BYTES)
    {
        memcpy(op.data, expected + op.offset, op.length);
        assert(Model_Call(space, &op, readback) == SS_STORAGE_OK);
    }
    assert(Model_Call(space, &op, readback) == SS_STORAGE_INVALID);
    op.offset = 499u;
    memset(op.data, 0x5a, sizeof(op.data));
    memcpy(expected + op.offset, op.data, op.length);
    assert(Model_Call(space, &op, readback) == SS_STORAGE_OK);
    /* Another namespace must not see the first file by the same wire ID. */
    SsMediaNamespace second = *space;
    second.first += 1u;
    second.count = 1u;
    op.action = SS_STORAGE_READ;
    op.offset = 0u;
    assert(Model_Call(&second, &op, readback) == SS_STORAGE_NOT_FOUND);
    op.action = SS_STORAGE_WRITE;
    assert(Model_Call(&second, &op, readback) == SS_STORAGE_OK);
    op.offset = 33u;
    assert(Model_Call(&second, &op, readback) == SS_STORAGE_INVALID);
    op.action = SS_STORAGE_READ;
    op.offset = 1u;
    assert(Model_Call(&second, &op, readback) == SS_STORAGE_INVALID);
    assert(Model_Unmount() == SS_STORAGE_OK);
    assert(Model_Mount(space->volume, 0u) == SS_STORAGE_OK);
    for (op.offset = 0u; op.offset < sizeof(expected); op.offset += SS_STORAGE_BYTES)
    {
        assert(Model_Call(space, &op, readback) == SS_STORAGE_OK);
        assert(memcmp(readback, expected + op.offset, op.length) == 0);
    }
    op.file = 1u;
    op.offset = 0u;
    assert(Model_Call(space, &op, readback) == SS_STORAGE_OK);
    assert(memcmp(op.data, readback, op.length) == 0);
}

static void Model_Fault(SsMediaNamespace *space)
{
    uint8_t result[SS_STORAGE_BYTES] = {0};
    SsStorageOp op = {.action = SS_STORAGE_WRITE, .offset = 65u, .length = 2u, .data = {3u, 4u}};
    Model_FailSync(1u);
    assert(Model_Call(space, &op, result) == SS_STORAGE_IO && space->volume->faulted);
    Model_FailSync(0u);
    const MediaTraffic start = Model_GetTraffic();
    op.action = SS_STORAGE_READ;
    SsMediaNamespace another = *space;
    another.first = 0u;
    assert(Model_Call(&another, &op, result) == SS_STORAGE_IO);
    const MediaTraffic end = Model_GetTraffic();
    assert(start.reads == end.reads && start.writes == end.writes &&
           start.erases == end.erases && start.syncs == end.syncs);
    assert(start.reads && start.writes && start.syncs);
    if (space->volume->littlefs) { assert(start.erases); }
    printf("PASS transfer, remount, boundaries and sync fault. Reads %u, writes %u, erases %u, syncs %u\n",
           start.reads, start.writes, start.erases, start.syncs);
}

int main(void)
{
    SsMediaState state = {0};
    SsMediaNamespace space = {.volume = &state, .first = 65534u, .count = 2u, .limit = 1024u, .writable = 1u};
    assert(Model_Mount(&state, 1u) == SS_STORAGE_OK);
    Model_Reject(&space);
    Model_RoundTrip(&space);
    Model_Fault(&space);
    assert(Model_Unmount() == SS_STORAGE_OK);
    return 0;
}
