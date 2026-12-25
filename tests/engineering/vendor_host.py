"""Control-flow tests of the generated C dispatch with a synthetic register bank.

The actual CMSIS and HAL sources are used separately by the ARM link tests.
"""
import subprocess
from pathlib import Path
from arm_fixture import ROOT

MOCK=r"""
#include <assert.h>
#include <stdint.h>
#include "ss_driver.h"
#include "ss_kernel.h"

static uint32_t context;
static uint16_t thread;
static uint32_t sends;
static uint32_t last_address;


static uint32_t BridgeMock_Context(void) { return context; }
#define __DSB() ((void)0)
#define __get_IPSR BridgeMock_Context
#define __get_PRIMASK BridgeMock_Context
#define __get_BASEPRI BridgeMock_Context
#define __get_FAULTMASK BridgeMock_Context

SsId ss_kernel_thread_id(void) { return thread; }

typedef struct { uint32_t BSRR, DR, SR; } USART_TypeDef;
static USART_TypeDef a, b, u1, u2;
#define GPIOA (&a)
#define GPIOB (&b)
#define USART1 (&u1)
#define USART2 (&u2)
#define SPI1 NULL
#define I2C1 NULL
#define READ_REG(S) (S)
#define WRITE_REG(S, V) ((S) = (V))
#define GPIO_PIN_SET 1u
#define GPIO_PIN_RESET 0u
#define HAL_GPIO_ReadPin(p,n) ((uint32_t)(((p)->DR & (n)) != 0u))
#define HAL_GPIO_WritePin(p,n,v) ((p)->DR = (v) ? (n) : 0u)
#define LL_GPIO_IsInputPinSet(p,n) HAL_GPIO_ReadPin(p,n)
#define LL_GPIO_SetOutputPin(p,n) ((p)->DR |= (n))
#define LL_GPIO_ResetOutputPin(p,n) ((p)->DR &= ~(n))

typedef struct { USART_TypeDef *Instance; } UART_HandleTypeDef;
#define UART_FLAG_ORE 8u
#define UART_FLAG_FE 2u
#define UART_FLAG_NE 4u
#define UART_FLAG_PE 1u
#define UART_FLAG_RXNE 32u
#define UART_FLAG_TXE 128u
#define __HAL_UART_GET_FLAG(p,s) (((p)->Instance->SR & (s)) != 0u)
#define __HAL_UART_CLEAR_OREFLAG(p) ((p)->Instance->SR &= ~15u)
#define LL_USART_IsActiveFlag_TXE(p) ((p)->SR & 128u)
#define LL_USART_IsActiveFlag_RXNE(p) ((p)->SR & 32u)
#define LL_USART_IsActiveFlag_ORE(p) ((p)->SR & 8u)
#define LL_USART_IsActiveFlag_FE(p) ((p)->SR & 2u)
#define LL_USART_IsActiveFlag_NE(p) ((p)->SR & 4u)
#define LL_USART_IsActiveFlag_PE(p) ((p)->SR & 1u)
#define LL_USART_ClearFlag_ORE(p) ((p)->SR &= ~15u)
#define LL_USART_ReceiveData9(p) ((p)->DR)
#define LL_USART_TransmitData9(p,v) ((p)->DR = (v))

typedef enum { HAL_OK, HAL_TIMEOUT, HAL_BUSY, HAL_ERROR } HAL_StatusTypeDef;
static HAL_StatusTypeDef bus_result;
typedef struct {
    void *Instance;
    struct { uint32_t Mode, Direction, DataSize, NSS, CRCCalculation, AddressingMode; } Init;
    uint32_t State;
    uint8_t *pBuffPtr, *pTxBuffPtr, *pRxBuffPtr;
} SPI_HandleTypeDef;
typedef SPI_HandleTypeDef I2C_HandleTypeDef;

#define SPI_MODE_MASTER 1u
#define SPI_DIRECTION_2LINES 2u
#define SPI_DATASIZE_8BIT 8u
#define SPI_NSS_SOFT 1u
#define SPI_CRCCALCULATION_DISABLE 0u
#define HAL_SPI_STATE_READY 1u
#define I2C_ADDRESSINGMODE_7BIT 7u
#define HAL_I2C_STATE_READY 1u
#define I2C_MEMADD_SIZE_8BIT 1u

static HAL_StatusTypeDef HAL_SPI_TransmitReceive(SPI_HandleTypeDef *bus, uint8_t *out,
                             uint8_t *in, uint16_t count, uint32_t timeout)
{
    assert(bus->Init.DataSize == 8u && timeout == 5u && a.BSRR == (1u << 20));
    bus->pTxBuffPtr = out;
    bus->pRxBuffPtr = in;
    sends++;
    for (uint16_t i = 0u; i < count; ++i) { in[i] = (uint8_t)(out[i] + i + 1u); }
    return bus_result;
}

static HAL_StatusTypeDef BridgeMock_Memory(I2C_HandleTypeDef *bus, uint16_t addr, uint16_t reg,
                            uint16_t width, uint8_t *data, uint16_t len, uint32_t timeout)
{
    assert(bus->Init.AddressingMode == 7u && width == 1u && len == 1u && timeout == 5u);
    bus->pBuffPtr = data;
    last_address = addr;
    sends++;
    *data = (uint8_t)reg;
    return bus_result;
}
#define HAL_I2C_Mem_Read BridgeMock_Memory
#define HAL_I2C_Mem_Write BridgeMock_Memory
#include "ss_vendor_bridge.c"

SsResult __real_ss_driver_gpio_read(SsId id, uint32_t pin, uint32_t *value)
{
    assert(id == 2u && pin == 13u);
    *value = 42u;
    return SS_OK;
}

int main(void)
{
    uint32_t value = 7u;
    assert(__wrap_ss_driver_gpio_read(2u,13u,&value) == SS_OK && value == 42u);
    thread = 1u;
    assert(__wrap_ss_driver_gpio_write(0u,0u,1u) == SS_DENIED && !a.DR);
    thread = 0u;
    context = 1u;
    assert(__wrap_ss_driver_gpio_write(0u,0u,1u) == SS_CONTEXT && !a.DR);
    context = 0u;
    assert(__wrap_ss_driver_gpio_write(0u,0u,1u) == SS_OK && a.DR == 1u);
    assert(__wrap_ss_driver_gpio_write(0u,32u,0u) == SS_INVALID && a.DR == 1u);
    assert(__wrap_ss_driver_gpio_write(1u,0u,1u) == SS_INVALID && !b.DR);
    b.DR = 1u;
    assert(__wrap_ss_driver_gpio_read(1u,0u,NULL) == SS_INVALID);
    assert(__wrap_ss_driver_gpio_read(1u,0u,&value) == SS_OK && value == 1u);

    for (uint16_t n = 3u; n <= 4u; ++n)
    {
        USART_TypeDef *port = n == 3u ? USART1 : USART2;
        assert(__wrap_ss_driver_uart_send_try(n,256u) == SS_INVALID);
        assert(__wrap_ss_driver_uart_send_try(n,5u) == SS_WOULD_BLOCK);
        port->SR = 128u;
        assert(__wrap_ss_driver_uart_send_try(n,5u) == SS_OK && port->DR == 5u);
        assert(__wrap_ss_driver_uart_receive_try(n,&value) == SS_WOULD_BLOCK);
        port->SR = 40u;
        assert(__wrap_ss_driver_uart_receive_try(n,&value) == SS_OVERFLOW);
        port->SR = 34u;
        assert(__wrap_ss_driver_uart_receive_try(n,&value) == SS_IO);
        port->SR = 32u;
        port->DR = 0x3ffu;
        assert(__wrap_ss_driver_uart_receive_try(n,&value) == SS_OK && value == 255u);
    }

    assert(__wrap_ss_driver_spi_transfer_word(5u,0u,0x1234u,&value) == SS_OK);
    assert(value == 0x1336u && a.BSRR == 16u);
    bus_result = HAL_TIMEOUT;
    assert(__wrap_ss_driver_spi_transfer(5u,0u,1u,&value) == SS_TIMEOUT);
    assert(a.BSRR == 16u && value == 0x1336u && sends == 2u);
    assert(__wrap_ss_driver_spi_transfer(5u,0u,1u,&value) == SS_STATE && sends == 2u);

    bus_result = HAL_OK;
    assert(__wrap_ss_driver_i2c_read(6u,0x78u,2u,&value) == SS_INVALID);
    assert(__wrap_ss_driver_i2c_read(6u,0x52u,2u,&value) == SS_OK);
    assert(last_address == 0xa4u && value == 2u && port_I2C1.pBuffPtr == NULL);
    bus_result = HAL_BUSY;
    assert(__wrap_ss_driver_i2c_write(6u,0x52u,2u,15u) == SS_BUSY);
    assert(__wrap_ss_driver_i2c_read(6u,0x52u,2u,&value) == SS_STATE && sends == 4u);
    return 0;
}
"""


def check(folder,source):
    folder.mkdir()
    (folder/"ss_vendor_bridge.c").write_bytes(source.read_bytes())
    for suffix in ["hal","ll_usart","ll_gpio"]:
        (folder/("stm32f4xx_"+suffix+".h")).write_text("/* declarations from harness */\n",encoding="ascii")
    # Test calls only mapped IDs, with a single explicit native fallback.
    import re
    stubs=[]
    for name,signature in re.findall(r"extern SsResult (__real_\w+)\((.+?)\);",source.read_text("utf8")):
        if name!="__real_ss_driver_gpio_read":
            stubs.append(f"SsResult {name}({signature}) {{ assert(0); return SS_INVALID; }}\n")
    unit=folder/"test.c"
    unit.write_text(MOCK+"\n"+"".join(stubs),"utf8")
    exe=folder/"test.exe"
    subprocess.run(["gcc","-std=c11","-Werror","-Wall","-I",ROOT/"sdk/c/include",unit,"-o",exe],check=True,timeout=20)
    subprocess.run([exe],check=True,timeout=3)
    print("PASS generated bridge mock: ownership, masked context, pin, UART, CS release and quarantine")
