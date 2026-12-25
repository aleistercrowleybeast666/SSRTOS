#include "ss_services.h"
#include "ss_media.h"
#include "ss_store.h"

#ifdef SS_STORAGE_CONTROLLER_QUADSPI
#define SS_MEDIA_SECTOR 4096u
#define SS_MEDIA_BLOCK 32u
#else
#define SS_MEDIA_SECTOR 512u
#define SS_MEDIA_BLOCK 512u
#endif

#ifndef SS_STORAGE_CARD_MAX_BLOCKS
#define SS_STORAGE_CARD_MAX_BLOCKS 1u
#endif

SsResult ss_driver_nor_try(SsId device, uint32_t code, uint32_t address,
    uint8_t *buffer, uint32_t bytes)
{
#ifdef SS_STORAGE_CONTROLLER_QUADSPI
    const uint32_t action = code & UINT32_C(255);
    const uint32_t phase = code >> 8u;
    const uint32_t count = ((action == SS_MEDIA_PROGRAM && phase == 0u) ||
        (action == SS_MEDIA_READ && phase == 1u)) ? SS_MEDIA_BLOCK : 0u;
    const uint32_t alignment = action == SS_MEDIA_ERASE ? SS_MEDIA_SECTOR : SS_MEDIA_BLOCK;

    if (device != SS_STORAGE_DEVICE) { return SS_DENIED; }
    if (phase > 2u || action < SS_MEDIA_READ || action > SS_MEDIA_ERASE ||
        address % alignment != 0u || bytes != count || ((buffer == NULL) != (count == 0u)))
    {
        return SS_INVALID;
    }
    if (action != SS_MEDIA_READ && SS_STORAGE_WRITABLE == 0u) { return SS_DENIED; }
    return ss_driver_media_try(device, code, address, buffer);
#else
    (void)device;
    (void)code;
    (void)address;
    (void)buffer;
    (void)bytes;
    return SS_UNSUPPORTED;
#endif
}

SsResult ss_driver_card_try(SsId device, uint32_t code, uint32_t first,
    uint32_t blocks, uint8_t *buffer)
{
#if defined(SS_STORAGE_CONTROLLER_SDIO) || defined(SS_STORAGE_CONTROLLER_SDMMC1) || defined(SS_STORAGE_CONTROLLER_SDMMC2)
    const uint32_t action = code & UINT32_C(255);
    const uint32_t phase = code >> 8u;
    if (device != SS_STORAGE_DEVICE) { return SS_DENIED; }
    if (blocks == 0u || blocks > SS_STORAGE_CARD_MAX_BLOCKS || blocks > 4u ||
        first > UINT32_MAX - (blocks - 1u) || phase > 2u ||
        (action != SS_MEDIA_READ && action != SS_MEDIA_PROGRAM))
    {
        return SS_INVALID;
    }
    if ((buffer != NULL) != ((action == SS_MEDIA_PROGRAM && phase == 0u) ||
        (action == SS_MEDIA_READ && phase == 1u)))
    {
        return SS_INVALID;
    }
    return ss_driver_media_try(device, code | ((blocks - 1u) << 16u), first, buffer);
#else
    (void)device;
    (void)code;
    (void)first;
    (void)blocks;
    (void)buffer;
    return SS_UNSUPPORTED;
#endif
}

typedef enum
{
    MEDIA_IDLE, MEDIA_READING, MEDIA_STAGED, MEDIA_PROGRAMMING, MEDIA_WRITTEN, MEDIA_VERIFYING
} MediaState;

static struct
{
    MediaState state;
    SsStorageOp operation;
    uint32_t address, within;
} s_media;

static SsStorageResult Media_Locate(const SsMediaVolume *v, const SsStorageOp *op)
{
    if (v == NULL || v->files == NULL || v->count == 0u || v->count > 32u ||
        op->file >= v->count || op->length == 0u || op->length > SS_STORAGE_BYTES ||
        op->offset > UINT32_MAX - op->length ||
        op->offset % SS_MEDIA_BLOCK + op->length > SS_MEDIA_BLOCK)
    {
        return SS_STORAGE_INVALID;
    }
    if (op->action != SS_STORAGE_READ &&
        (op->action != SS_STORAGE_WRITE || SS_STORAGE_WRITABLE == 0u))
    {
        return SS_STORAGE_DENIED;
    }
    const SsMediaExtent file = v->files[op->file];
    const uint32_t sector = op->offset / SS_MEDIA_SECTOR;
    if (sector >= file.count) { return SS_STORAGE_NO_SPACE; }
    for (uint32_t i = 0u; i < v->count; ++i)
    {
        const SsMediaExtent other = v->files[i];
        if (other.count == 0u || other.count - 1u > UINT32_MAX - other.first)
        {
            return SS_STORAGE_INVALID;
        }
        if (i != op->file && (other.first <= file.first ?
            file.first - other.first < other.count : other.first - file.first < file.count))
        {
            return SS_STORAGE_DENIED;
        }
    }
#ifdef SS_STORAGE_CONTROLLER_QUADSPI
    if (file.first + sector >= 2048u) { return SS_STORAGE_INVALID; }
    s_media.address = (file.first + sector) * SS_MEDIA_SECTOR +
                      (op->offset % SS_MEDIA_SECTOR / SS_MEDIA_BLOCK) * SS_MEDIA_BLOCK;
#else
    s_media.address = file.first + sector;
#endif
    s_media.within = op->offset % SS_MEDIA_BLOCK;
    return SS_STORAGE_OK;
}

static SsStorageResult Media_Finish(SsResult r)
{
    s_media.state = MEDIA_IDLE;
    switch (r)
    {
        case SS_OK: return SS_STORAGE_OK;
        case SS_TIMEOUT: return SS_STORAGE_TIMEOUT;
        case SS_DENIED: return SS_STORAGE_DENIED;
        case SS_FULL: return SS_STORAGE_NO_SPACE;
        case SS_FAULT: return SS_STORAGE_QUARANTINED;
        case SS_UNSUPPORTED: return SS_STORAGE_OFFLINE;
        case SS_INVALID: return SS_STORAGE_INVALID;
        case SS_BUSY: return SS_STORAGE_BUSY;
        default: return SS_STORAGE_IO;
    }
}

static SsStorageResult Media_Abort(void)
{
    const MediaState old = s_media.state;
    s_media.state = MEDIA_IDLE;
    if (old == MEDIA_STAGED) { return SS_STORAGE_OK; }
    if (old == MEDIA_IDLE || old == MEDIA_WRITTEN) { return SS_STORAGE_STATE; }
    const uint32_t code = old == MEDIA_PROGRAMMING ? SS_MEDIA_PROGRAM : SS_MEDIA_READ;
    const SsResult status = ss_driver_media_try(SS_STORAGE_DEVICE, code | SS_MEDIA_CANCEL,
                                                s_media.address, NULL);
    /* Verification can be cancelled but the preceding write cannot be undone. */
    if (old == MEDIA_VERIFYING) { return SS_STORAGE_STATE; }
    return status == SS_OK ? SS_STORAGE_OK : SS_STORAGE_QUARANTINED;
}

static SsStorageResult Media_Issue(uint32_t command, MediaState next, uint8_t *block)
{
    const SsResult r = ss_driver_media_try(SS_STORAGE_DEVICE, command, s_media.address, block);
    if (r != SS_WOULD_BLOCK) { return Media_Finish(r == SS_OK ? SS_IO : r); }
    s_media.state = next;
    return SS_STORAGE_WAIT;
}

static SsStorageResult Media_Read(const SsStorageOp *op, uint8_t *output, uint8_t *block)
{
    const SsResult r = ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL,
                                          s_media.address, block);
    if (r == SS_WOULD_BLOCK) { return SS_STORAGE_WAIT; }
    if (r != SS_OK) { return Media_Finish(r); }
    if (op->action == SS_STORAGE_READ)
    {
        for (uint32_t i = 0u; i < op->length; ++i) { output[i] = block[s_media.within + i]; }
        return Media_Finish(SS_OK);
    }
#if SS_STORAGE_WRITABLE
    uint8_t *copy = ss_service_store_buffer();
    if (s_media.state == MEDIA_VERIFYING)
    {
        for (uint32_t i = 0u; i < SS_MEDIA_BLOCK; ++i)
        {
            if (block[i] != copy[i]) { return Media_Finish(SS_IO); }
        }
        return Media_Finish(SS_OK);
    }
    for (uint32_t i = 0u; i < SS_MEDIA_BLOCK; ++i) { copy[i] = block[i]; }
    for (uint32_t i = 0u; i < op->length; ++i) { copy[s_media.within + i] = op->data[i]; }
    s_media.state = MEDIA_STAGED;
    return SS_STORAGE_WAIT;
#else
    return Media_Finish(SS_DENIED);
#endif
}

static SsStorageResult Media_Progress(const SsStorageOp *op, uint8_t *output)
{
    uint8_t block[SS_MEDIA_BLOCK];
    switch (s_media.state)
    {
        case MEDIA_READING:
        case MEDIA_VERIFYING:
            return Media_Read(op, output, block);
#if SS_STORAGE_WRITABLE
        case MEDIA_STAGED:
        {
            const uint8_t *copy = ss_service_store_buffer();
            for (uint32_t i = 0u; i < SS_MEDIA_BLOCK; ++i) { block[i] = copy[i]; }
            return Media_Issue(SS_MEDIA_PROGRAM, MEDIA_PROGRAMMING, block);
        }
        case MEDIA_PROGRAMMING:
        {
            const SsResult r = ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_PROGRAM | SS_MEDIA_POLL,
                                                   s_media.address, NULL);
            if (r == SS_WOULD_BLOCK) { return SS_STORAGE_WAIT; }
            if (r != SS_OK) { return Media_Finish(r); }
            s_media.state = MEDIA_WRITTEN;
            return SS_STORAGE_WAIT;
        }
        case MEDIA_WRITTEN:
            return Media_Issue(SS_MEDIA_READ, MEDIA_VERIFYING, NULL);
#endif
        default: return SS_STORAGE_STATE;
    }
}

SsStorageResult ss_service_media_step(void *volume, SsStoragePhase phase,
    const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES])
{
    if (phase == SS_STORAGE_ABORT) { return Media_Abort(); }
    if (op == NULL || output == NULL) { return SS_STORAGE_INVALID; }
    if (phase == SS_STORAGE_POLL)
    {
#if defined(SS_STORAGE_CONTROLLER_SDIO) || defined(SS_STORAGE_CONTROLLER_SDMMC1) || defined(SS_STORAGE_CONTROLLER_SDMMC2)
        /* Amortize queue/cancel checks without extending a privileged
         * section. Every poll is a separate SVC. Return at state changes
         * so a pending cancellation can precede a new program command. */
        for (uint32_t n = 0u; n < 8u; ++n)
        {
            const MediaState previous = s_media.state;
            const SsStorageResult progress = Media_Progress(&s_media.operation, output);
            if (progress != SS_STORAGE_WAIT || previous != s_media.state) { return progress; }
        }
        return SS_STORAGE_WAIT;
#else
        return Media_Progress(&s_media.operation, output);
#endif
    }
    if (phase != SS_STORAGE_BEGIN || s_media.state != MEDIA_IDLE) { return SS_STORAGE_STATE; }
    const SsStorageResult r = Media_Locate(volume, op);
    if (r != SS_STORAGE_OK) { return r; }
    s_media.operation = *op;
    return Media_Issue(SS_MEDIA_READ, MEDIA_READING, NULL);
}
