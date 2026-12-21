#ifndef __QUADSPI_H
#define __QUADSPI_H

#include <stdint.h>

/* STM32H743 RM0433, indirect mode, exclusively owned by the board demo.
 * MMIO is never called from a system handler. */
#define QUAD_REG(offset) (*(volatile uint32_t *)(uintptr_t)(UINT32_C(0x52005000) + (offset)))
#define QUAD_CR QUAD_REG(0u)
#define QUAD_DCR QUAD_REG(4u)
#define QUAD_SR QUAD_REG(8u)
#define QUAD_FCR QUAD_REG(12u)
#define QUAD_DLR QUAD_REG(16u)
#define QUAD_CCR QUAD_REG(20u)
#define QUAD_AR QUAD_REG(24u)
#define QUAD_DR (*(volatile uint8_t *)(uintptr_t)UINT32_C(0x52005020))
#define QUAD_TEF UINT32_C(1)
#define QUAD_TCF UINT32_C(2)
#define QUAD_BUSY (UINT32_C(1) << 5)
#define QUAD_LEVEL (UINT32_C(63) << 8)
#define QUAD_CLEAR UINT32_C(0x1b)
#define QUAD_INSTRUCTION (UINT32_C(1) << 8)
#define QUAD_ADDRESS ((UINT32_C(1) << 10) | (UINT32_C(2) << 12))
#define QUAD_DATA (UINT32_C(1) << 24)
#define QUAD_READ (UINT32_C(1) << 26)
#define QUAD_POLLS UINT32_C(100000)

#endif
