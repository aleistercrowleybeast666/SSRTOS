/* Host model of the two I2C v2 polling adapters. Exercises call order only. */
#include <stdio.h>
#include <stdlib.h>
#include "ss_driver.h"

#define REQUIRE(c) do { if (!(c)) { fprintf(stderr, "check failed at %d %s\n", __LINE__, #c); exit(1); } } while (0)

typedef struct
{
    uint32_t CR1, CR2, ISR, RXDR, TXDR;
} I2C_TypeDef;

typedef struct
{
    I2C_TypeDef *Instance;
} I2C_HandleTypeDef;

enum
{
    I2C_CR1_PE = 1,
    I2C_CR2_START = 1 << 13,
    I2C_CR2_STOP = 1 << 14,
    I2C_CR2_RD_WRN = 1 << 10,
    I2C_CR2_NBYTES_Pos = 16,
    I2C_CR2_AUTOEND = 1 << 25,
    I2C_ISR_NACKF = 16,
    I2C_ISR_BERR = 1 << 8,
    I2C_ISR_ARLO = 1 << 9,
    I2C_ISR_OVR = 1 << 10,
    I2C_ISR_TIMEOUT = 1 << 12,
    I2C_ISR_RXNE = 4,
    I2C_ISR_STOPF = 32,
    I2C_ISR_TXIS = 2,
    I2C_ISR_BUSY = 1 << 15,
    I2C_ISR_TC = 64,
    I2C_FLAG_STOPF = I2C_ISR_STOPF,
    I2C_FLAG_BUSY = I2C_ISR_BUSY,
    LL_I2C_ADDRSLAVE_7BIT = 0,
    LL_I2C_MODE_SOFTEND = 0,
    LL_I2C_MODE_AUTOEND = I2C_CR2_AUTOEND,
    LL_I2C_GENERATE_START_WRITE = I2C_CR2_START,
    LL_I2C_GENERATE_RESTART_7BIT_READ = I2C_CR2_START | I2C_CR2_RD_WRN
};

static I2C_TypeDef portA;
static uint32_t injections;
static uint32_t starts;
static uint32_t writes;
static uint32_t stops;

static void Port_Write(uint32_t *reg, uint32_t data)
{
    I2C_TypeDef *const io = &portA;
    *reg = data;
    if (reg == &io->CR2)
    {
        if (data == 0u)
        {
            REQUIRE(io->ISR == 0u);
            return;
        }
        REQUIRE((data & 1023u) == 0xa4u && (data & I2C_CR2_START) != 0u);
        ++starts;
        if (data & I2C_CR2_RD_WRN)
        {
            REQUIRE(io->ISR == I2C_ISR_TC && (data & I2C_CR2_AUTOEND) != 0u);
            REQUIRE(((data >> 16) & 255u) == 1u);
            io->RXDR = 0x2bu;
            io->ISR = I2C_ISR_RXNE | I2C_ISR_STOPF;
        }
        else
        {
            REQUIRE(((data >> 16) & 255u) == ((data & I2C_CR2_AUTOEND) ? 2u : 1u));
            io->ISR = injections ? injections : I2C_ISR_TXIS;
        }
    }
    else
    {
        REQUIRE(reg == &io->TXDR && io->ISR == I2C_ISR_TXIS);
        REQUIRE(data == (writes == 0u ? 7u : 0x5au));
        ++writes;
        io->ISR = !(io->CR2 & I2C_CR2_AUTOEND) ? I2C_ISR_TC :
                  (writes == 1u ? I2C_ISR_TXIS : I2C_ISR_STOPF);
    }
}

static uint32_t Port_Read(uint32_t *reg)
{
    if (reg == &portA.RXDR)
    {
        REQUIRE(portA.ISR == (I2C_ISR_RXNE | I2C_ISR_STOPF));
        portA.ISR = I2C_ISR_STOPF;
    }
    return *reg;
}

static void Port_Clear(void)
{
    REQUIRE(portA.ISR == I2C_ISR_STOPF);
    portA.ISR = 0u;
}

#define READ_REG(reg) Port_Read(&(reg))
#define WRITE_REG(reg,val) Port_Write(&(reg),val)
#define SET_BIT(reg,val) do { (reg)|=(val); ++stops; } while (0)
#define __HAL_I2C_GET_FLAG(p,f) (((p)->Instance->ISR & (f)) != 0u)
#define __HAL_I2C_CLEAR_FLAG(p,f) Port_Clear()
#define LL_I2C_IsActiveFlag_BUSY(p) (((p)->ISR & I2C_ISR_BUSY) != 0u)
#define LL_I2C_HandleTransfer(p,a,t,c,m,op) WRITE_REG((p)->CR2,(a)|(t)|((c)<<16)|(m)|(op))
#define LL_I2C_TransmitData8(p,v) WRITE_REG((p)->TXDR,v)
#define LL_I2C_ReceiveData8(p) READ_REG((p)->RXDR)
#define LL_I2C_ClearFlag_STOP(p) Port_Clear()
#include "generated_i2c.inc"

static void Port_Reset(uint32_t fault)
{
    portA = (I2C_TypeDef){.CR1=I2C_CR1_PE};
    injections = fault;
    starts = writes = stops = 0u;
}

int main(void)
{
    I2C_HandleTypeDef hal = {.Instance = &portA};
    uint32_t value = 42u;
    uint8_t failed = 0u;

    Port_Reset(0u);
    REQUIRE(Bridge_HalI2c(&hal, &failed, 120u, 7u, 0u, &value) == SS_INVALID);
    REQUIRE(Bridge_HalI2c(&hal, &failed, 82u, 7u, 0u, &value) == SS_OK);
    REQUIRE(value == 0x2bu && starts == 2u && writes == 1u && portA.CR2 == 0u);
    Port_Reset(0u);
    REQUIRE(Bridge_LlI2c(&portA, &failed, 82u, 7u, 0x5au, NULL) == SS_OK);
    REQUIRE(starts == 1u && writes == 2u && portA.CR2 == 0u);
    Port_Reset(0u);
    REQUIRE(Bridge_LlI2c(&portA, &failed, 82u, 7u, 0u, &value) == SS_OK);
    REQUIRE(starts == 2u && writes == 1u && portA.CR2 == 0u);
    Port_Reset(0u);
    REQUIRE(Bridge_HalI2c(&hal, &failed, 82u, 7u, 0x5au, NULL) == SS_OK);
    REQUIRE(starts == 1u && writes == 2u && portA.CR2 == 0u);

    Port_Reset(I2C_ISR_ARLO | I2C_ISR_BUSY);
    REQUIRE(Bridge_HalI2c(&hal, &failed, 82u, 7u, 0u, &value) == SS_IO);
    REQUIRE(Bridge_HalI2c(&hal, &failed, 82u, 7u, 0u, &value) == SS_STATE);
    REQUIRE(starts == 1u && stops == 0u && writes == 0u);
    Port_Reset(I2C_ISR_BUSY);
    failed = 0u;
    REQUIRE(Bridge_LlI2c(&portA, &failed, 82u, 7u, 0u, &value) == SS_TIMEOUT);
    REQUIRE(failed && starts == 1u && stops == 1u);
    Port_Reset(I2C_ISR_NACKF | I2C_ISR_STOPF);
    failed = 0u;
    REQUIRE(Bridge_LlI2c(&portA, &failed, 82u, 7u, 0u, &value) == SS_IO);
    REQUIRE(failed && starts == 1u && stops == 0u && value == 0x2bu);
    Port_Reset(0u);
    failed = 0u;
    portA.ISR = I2C_ISR_BUSY;
    REQUIRE(Bridge_HalI2c(&hal, &failed, 82u, 7u, 0u, &value) == SS_BUSY);
    REQUIRE(starts == 0u && stops == 0u && value == 0x2bu);
    return 0;
}
