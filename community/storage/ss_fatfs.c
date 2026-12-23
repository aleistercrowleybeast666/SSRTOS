/* Optional owner-side adapter, ChaN FatFs R0.12c, drive 0, narrow names. */
#include "media_internal.h"
#include "ff.h"

#if _FATFS != 68300 || _LFN_UNICODE || _FS_MINIMIZE > 2 || _USE_LFN == 3
#error "Use the reviewed R0.12c non-heap configuration"
#endif

static SsStorageResult Fat_Translate(FRESULT code)
{
    switch (code)
    {
        case FR_OK: return SS_STORAGE_OK;
        case FR_NO_FILE: case FR_NO_PATH: return SS_STORAGE_NOT_FOUND;
        case FR_DENIED: case FR_WRITE_PROTECTED: return SS_STORAGE_DENIED;
        case FR_LOCKED: case FR_TOO_MANY_OPEN_FILES: return SS_STORAGE_BUSY;
        case FR_TIMEOUT: return SS_STORAGE_TIMEOUT;
        default: return SS_STORAGE_IO;
    }
}

static SsStorageResult Fat_Transfer(FIL *file, const SsStorageOp *op, uint8_t *output)
{
    const FSIZE_t size = f_size(file);
    if (op->offset > size || (op->action == SS_STORAGE_READ && op->length > size - op->offset))
    {
        return SS_STORAGE_INVALID;
    }
    const FRESULT position = f_lseek(file, op->offset);
    if (position != FR_OK) { return Fat_Translate(position); }
    if (f_tell(file) != op->offset) { return SS_STORAGE_IO; }
    UINT count = 0u;
    FRESULT status;
    if (op->action == SS_STORAGE_READ)
    {
        status = f_read(file, output, op->length, &count);
    }
#if _FS_READONLY
    else { return SS_STORAGE_DENIED; }
#else
    else { status = f_write(file, op->data, op->length, &count); }
#endif
    if (status != FR_OK) { return Fat_Translate(status); }
    return count == op->length ? SS_STORAGE_OK : SS_STORAGE_IO;
}

SsStorageResult ss_service_storage_fatfs(void *context, const SsStorageOp *op,
                                        uint8_t output[SS_STORAGE_BYTES])
{
    const SsMediaNamespace *space = context;
    char path[16] = "0:";
    SsStorageResult status = Media_Resolve(space, op, output, path + 2);
    if (status != SS_STORAGE_OK) { return status; }
    if (space->volume->littlefs != NULL) { return SS_STORAGE_INVALID; }
    BYTE mode = FA_READ;
    if (op->action == SS_STORAGE_WRITE)
    {
#if _FS_READONLY
        return SS_STORAGE_DENIED;
#else
        mode = FA_WRITE;
        if (op->offset == 0u) { mode |= FA_OPEN_ALWAYS; }
#endif
    }
    FIL file;
    status = Fat_Translate(f_open(&file, path, mode));
    if (status == SS_STORAGE_OK)
    {
        status = Fat_Transfer(&file, op, output);
        /* f_close also syncs. Never return success if it failed. */
        if (f_close(&file) != FR_OK) { status = SS_STORAGE_IO; }
    }
    return Media_Finish(space->volume, status);
}
