/* Host control-flow model. No electrical, timing or MCU emulation claim. */
#include <stdio.h>
#include <stdlib.h>
#define assert(check) do { if (!(check)) { fprintf(stderr, "check failed at %u %s\n", __LINE__, #check); exit(1); } } while (0)
#include "ss_driver.h"

typedef struct
{
    uint32_t CR1, CR2, SR;
    uint8_t TXDR, RXDR;
} SPI_TypeDef;

typedef struct
{
    SPI_TypeDef *Instance;
} SPI_HandleTypeDef;

enum
{
    SPI_CR1_SSI = 1u << 12,
    SPI_CR1_SPE = 1u,
    SPI_CR1_CSTART = 1u << 9,
    SPI_CR1_CSUSP = 1u << 10,
    SPI_CR2_TSIZE = 0xffffu,
    SPI_SR_RXP = 1u,
    SPI_SR_TXP = 2u,
    SPI_SR_EOT = 8u,
    SPI_SR_UDR = 32u,
    SPI_SR_OVR = 64u,
    SPI_SR_CRCE = 128u,
    SPI_SR_TIFRE = 256u,
    SPI_SR_MODF = 512u,
    SPI_SR_SUSP = 2048u,
    SPI_SR_TXC = 4096u
};

static uint32_t nop_count;
static uint32_t expected;
static uint32_t mode;
static uint32_t line;
static uint32_t starts;
static uint32_t suspended;

static void Port_Enable(SPI_TypeDef *port)
{
    assert(port->CR1 == SPI_CR1_SSI);
    assert(line == (8u << 16));
    port->CR1 |= SPI_CR1_SPE;
    port->SR = SPI_SR_TXP;
    nop_count = 0u;
}

static void Port_Start(SPI_TypeDef *port)
{
    assert(port->CR1 == (SPI_CR1_SSI | SPI_CR1_SPE));
    assert(port->TXDR == 0x34u && (port->CR2 == 1u || port->CR2 == 2u));
    ++starts;
    if (mode == 0u)
    {
        port->RXDR = 0x5au;
        port->SR = SPI_SR_RXP | SPI_SR_EOT | SPI_SR_TXC;
    }
    else
    {
        port->CR1 |= SPI_CR1_CSTART;
        port->SR = mode == 1u ? SPI_SR_OVR : 0u;
    }
}

static void Port_Set(SPI_TypeDef *port, uint32_t bits)
{
    if (bits == SPI_CR1_CSTART)
    {
        Port_Start(port);
        return;
    }
    assert(bits == SPI_CR1_CSUSP && (port->CR1 & SPI_CR1_CSTART));
    port->SR |= SPI_SR_SUSP;
    ++suspended;
}

static void Port_Disable(SPI_TypeDef *port)
{
    assert(line == (8u << 16));
    assert(nop_count == expected && (port->SR & SPI_SR_EOT) == 0u);
    port->CR1 = SPI_CR1_SSI;
    port->SR = 0u;
}

#define __NOP() (++nop_count)
#define __DSB() ((void)0)
#define WRITE_REG(r,v) ((r)=(v))
#define READ_REG(r) (r)
#define MODIFY_REG(r,m,v) ((r)=((r)&~(m))|(v))
#define SET_BIT(r,v) Port_Set(io,v)
#define __HAL_SPI_ENABLE(h) Port_Enable((h)->Instance)
#define __HAL_SPI_DISABLE(h) Port_Disable((h)->Instance)
#define __HAL_SPI_CLEAR_EOTFLAG(h) ((h)->Instance->SR &= ~SPI_SR_EOT)
#define __HAL_SPI_CLEAR_TXTFFLAG(h) ((void)(h))
#define LL_SPI_Enable Port_Enable
#define LL_SPI_Disable Port_Disable
#define LL_SPI_SetTransferSize(p,n) ((p)->CR2=(n))
#define LL_SPI_TransmitData8(p,v) ((p)->TXDR=(v))
#define LL_SPI_StartMasterTransfer Port_Start
#define LL_SPI_ReceiveData8(p) ((p)->RXDR)
#define LL_SPI_ClearFlag_EOT(p) ((p)->SR &= ~SPI_SR_EOT)
#define LL_SPI_ClearFlag_TXTF(p) ((void)(p))
#include "generated_spi.inc"

int main(void)
{
    SPI_TypeDef spi1 = {.CR1 = SPI_CR1_SSI};
    SPI_TypeDef spi2 = {.CR1 = SPI_CR1_SSI};
    SPI_HandleTypeDef hal = {.Instance=&spi1};
    uint8_t a = 0u, b = 0u;
    uint32_t rx = 0u;
    expected = 64u;
    assert(Bridge_HalSpi(&hal, &a, &line, 8u, 256u, &rx, 1u, expected) == SS_INVALID);
    assert(starts == 0u && line == 0u);
    assert(Bridge_HalSpi(&hal, &a, &line, 8u, 0x1234u, &rx, 2u, expected) == SS_OK);
    assert(starts == 1u && rx == 0x5a5au && line == 8u);
    mode = 1u;
    assert(Bridge_HalSpi(&hal, &a, &line, 8u, 0x34u, &rx, 1u, expected) == SS_IO);
    assert(Bridge_HalSpi(&hal, &a, &line, 8u, 0x34u, &rx, 1u, expected) == SS_STATE);
    assert(a && !b && line == 8u && rx == 0x5a5au && suspended == 1u && starts == 2u);
    mode = 0u;
    expected = 128u;
    assert(Bridge_LlSpi(&spi2, &b, &line, 8u, 0x34u, &rx, 1u, expected) == SS_OK);
    assert(rx == 0x5au && line == 8u && starts == 3u);
    mode = 2u;
    assert(Bridge_LlSpi(&spi2, &b, &line, 8u, 0x34u, &rx, 1u, expected) == SS_TIMEOUT);
    assert(b && line == 8u && rx == 0x5au && starts == 4u && suspended == 2u);
    return 0;
}
