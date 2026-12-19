#ifndef __SS_TEST_H
#define __SS_TEST_H

#include <stdint.h>

/* Available only in the simulation image. Never from an ISR. A zero
 * result reports success only when the configured criteria also hold. */
#if defined(SS_SIMULATION) && SS_SIMULATION
#ifdef __cplusplus
extern "C" [[noreturn]] void ss_arch_simulation_end(uint32_t result);
#else
_Noreturn void ss_arch_simulation_end(uint32_t result);
#endif
#endif

#endif
