#ifndef __INTEGER_H
#define __INTEGER_H

/* Host and Cortex-M use the same FatFs on-disk field widths. */
#include <stdint.h>
typedef int INT;
typedef unsigned int UINT;
typedef uint8_t BYTE;
typedef int16_t SHORT;
typedef uint16_t WORD;
typedef uint16_t WCHAR;
typedef int32_t LONG;
typedef uint32_t DWORD;
typedef uint64_t QWORD;

#endif
