/* Compare the freestanding routines to the host C library. Separate symbol
 * names keep the program startup and sanitizer runtime independent. */
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

void *Memory_Fill(void *dst, int value, size_t size);
void *Memory_Copy(void *restrict dst, const void *restrict src, size_t size);
void *Memory_Move(void *dst, const void *src, size_t size);
int Memory_Compare(const void *left, const void *right, size_t size);

static int Memory_Sign(int value)
{
    return (value > 0) - (value < 0);
}

int main(void)
{
    unsigned char original[97];
    unsigned char actual[97];
    unsigned char expected[97];
    for (size_t i = 0; i < sizeof original; ++i)
    {
        original[i] = (unsigned char)(i * 137u + 91u);
    }
    unsigned long cases = 0;
    for (size_t n = 0; n <= 64; ++n)
    {
        for (size_t dst = 0; dst <= 32; ++dst)
        {
            for (size_t src = 0; src <= 32; ++src)
            {
                int fill = (int)src * 171 - 255;
                memcpy(expected, original, sizeof original);
                memcpy(actual, original, sizeof original);
                assert(Memory_Move(actual + dst, actual + src, n) == actual + dst);
                memmove(expected + dst, expected + src, n);
                assert(memcmp(actual, expected, sizeof actual) == 0);
                assert(Memory_Compare(actual, expected, sizeof actual) == 0);
                assert(Memory_Fill(actual + dst, fill, n) == actual + dst);
                memset(expected + dst, fill, n);
                assert(memcmp(actual, expected, sizeof actual) == 0);
                int reference = memcmp(expected + dst, original + src, n);
                assert(Memory_Sign(Memory_Compare(actual + dst, original + src, n)) ==
                       Memory_Sign(reference));
                assert(Memory_Copy(actual + dst, original + src, n) == actual + dst);
                memcpy(expected + dst, original + src, n);
                assert(memcmp(actual, expected, sizeof actual) == 0);
                ++cases;
            }
        }
    }
    printf("PASS %lu freestanding memory cases\n", cases);
    return 0;
}
