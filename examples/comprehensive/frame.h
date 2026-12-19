#ifndef __FRAME_H
#define __FRAME_H

#include <stdint.h>

/* Four bytes, least significant first. A sequence byte, a little-endian
 * 16-bit command and an XOR check byte for accidental format errors. */
static inline uint32_t Frame_Encode(uint32_t sequence, uint32_t command)
{
    uint32_t octet = sequence & 255u;
    uint32_t check = 0xa5u ^ octet ^ (command & 255u) ^ ((command >> 8) & 255u);
    return octet | ((command & 65535u) << 8) | (check << 24);
}
#endif
