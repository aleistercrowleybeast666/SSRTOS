#ifndef __FREESTANDING_H
#define __FREESTANDING_H

#include <string.h>

/* Local to the littlefs translation unit. The kernel runtime does not link
 * a hosted string library. The adapter only constructs short 8.3 names. */
static inline int Path_Contains(const char *set, char value)
{
    while (*set != '\0')
    {
        if (*set == value) { return 1; }
        ++set;
    }
    return 0;
}

static inline size_t Path_GetSpan(const char *text, const char *set)
{
    size_t i = 0u;
    while (text[i] != '\0' && Path_Contains(set, text[i])) { ++i; }
    return i;
}

static inline size_t Path_GetPrefix(const char *text, const char *delimiters)
{
    size_t i = 0u;
    while (text[i] != '\0' && !Path_Contains(delimiters, text[i])) { ++i; }
    return i;
}

#define strspn Path_GetSpan
#define strcspn Path_GetPrefix

#endif
