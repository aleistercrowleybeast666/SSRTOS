/* Freestanding helpers GCC may emit even for a simple C aggregate assignment.
 * Each isolated application links its own used routines. No hosted runtime,
 * global state or access to privileged text. The names follow the C ABI. */
#include <stddef.h>
#include <stdint.h>

/* COFF has different weak-reference semantics. Only the target ELF objects
 * need to allow a strong application-provided replacement. */
#if defined(__ELF__)
#define SS_MEMORY_WEAK __attribute__((weak))
#else
#define SS_MEMORY_WEAK
#endif

SS_MEMORY_WEAK void *memset(void *dst, int value, size_t size)
{
    unsigned char *bytes = dst;
    for (size_t i = 0; i < size; ++i)
    {
        bytes[i] = (unsigned char)value;
    }
    return dst;
}

SS_MEMORY_WEAK void *memcpy(void *restrict dst, const void *restrict src, size_t size)
{
    unsigned char *to = dst;
    const unsigned char *from = src;
    for (size_t i = 0; i < size; ++i)
    {
        to[i] = from[i];
    }
    return dst;
}

SS_MEMORY_WEAK void *memmove(void *dst, const void *src, size_t size)
{
    unsigned char *to = dst;
    const unsigned char *from = src;
    if ((uintptr_t)to <= (uintptr_t)from)
    {
        for (size_t i = 0; i < size; ++i)
        {
            to[i] = from[i];
        }
    }
    else
    {
        while (size > 0u)
        {
            --size;
            to[size] = from[size];
        }
    }
    return dst;
}

SS_MEMORY_WEAK int memcmp(const void *left, const void *right, size_t size)
{
    const unsigned char *a = left;
    const unsigned char *b = right;
    for (size_t i = 0; i < size; ++i)
    {
        if (a[i] != b[i]) { return (int)a[i] - (int)b[i]; }
    }
    return 0;
}
