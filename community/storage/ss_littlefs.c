/* Optional owner-side adapter. A single file is open at a time. */
#include "media_internal.h"
#include "lfs.h"

#if LFS_VERSION != 0x0002000b || !defined(LFS_NO_MALLOC) || defined(LFS_READONLY)
#error "Use the reviewed littlefs v2.11 no-malloc read/write profile"
#endif

static SsStorageResult Little_Translate(int code)
{
    if (code == LFS_ERR_NOENT) { return SS_STORAGE_NOT_FOUND; }
    if (code == LFS_ERR_INVAL || code == LFS_ERR_FBIG) { return SS_STORAGE_INVALID; }
    return SS_STORAGE_IO;
}

static int Little_Overlaps(const void *cache, uint32_t size, const void *other, uint32_t length)
{
    if (other == NULL || length == 0u) { return 0; }
    const uintptr_t a = (uintptr_t)cache;
    const uintptr_t b = (uintptr_t)other;
    return a <= b ? b - a < size : a - b < length;
}

static SsStorageResult Little_Transfer(lfs_t *fs, lfs_file_t *file, const SsStorageOp *op, uint8_t *output)
{
    const lfs_soff_t length = lfs_file_size(fs, file);
    if (length < 0) { return Little_Translate(length); }
    if (op->offset > (uint32_t)length ||
        (op->action == SS_STORAGE_READ && op->length > (uint32_t)length - op->offset))
    {
        return SS_STORAGE_INVALID;
    }
    const lfs_soff_t position = lfs_file_seek(fs, file, (lfs_soff_t)op->offset, LFS_SEEK_SET);
    if (position < 0) { return Little_Translate(position); }
    if ((uint32_t)position != op->offset) { return SS_STORAGE_IO; }
    const lfs_ssize_t count = op->action == SS_STORAGE_READ ?
        lfs_file_read(fs, file, output, op->length) : lfs_file_write(fs, file, op->data, op->length);
    if (count < 0) { return Little_Translate(count); }
    return (uint32_t)count == op->length ? SS_STORAGE_OK : SS_STORAGE_IO;
}

SsStorageResult ss_service_storage_littlefs(void *context, const SsStorageOp *op,
                                           uint8_t output[SS_STORAGE_BYTES])
{
    const SsMediaNamespace *space = context;
    char path[14];
    SsStorageResult status = Media_Resolve(space, op, output, path);
    if (status != SS_STORAGE_OK) { return status; }
    SsMediaState *medium = space->volume;
    lfs_t *fs = medium->littlefs;
    if (fs == NULL || fs->cfg == NULL || medium->file_cache == NULL ||
        fs->cfg->cache_size == 0u || medium->cache_bytes < fs->cfg->cache_size ||
        Little_Overlaps(medium->file_cache, fs->cfg->cache_size, fs->cfg->read_buffer, fs->cfg->cache_size) ||
        Little_Overlaps(medium->file_cache, fs->cfg->cache_size, fs->cfg->prog_buffer, fs->cfg->cache_size) ||
        Little_Overlaps(medium->file_cache, fs->cfg->cache_size, fs->cfg->lookahead_buffer, fs->cfg->lookahead_size))
    {
        return SS_STORAGE_INVALID;
    }
    int flags = LFS_O_RDONLY;
    if (op->action == SS_STORAGE_WRITE)
    {
        flags = LFS_O_WRONLY;
        if (op->offset == 0u) { flags |= LFS_O_CREAT; }
    }
    const struct lfs_file_config cfg = {.buffer = medium->file_cache};
    lfs_file_t file;
    const int code = lfs_file_opencfg(fs, &file, path, flags, &cfg);
    if (code < 0) { return Media_Finish(medium, Little_Translate(code)); }
    status = Little_Transfer(fs, &file, op, output);
    if (lfs_file_close(fs, &file) < 0) { status = SS_STORAGE_IO; }
    return Media_Finish(medium, status);
}
