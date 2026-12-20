#include "tmp102.h"
#include "ss_driver.h"
#include "ss_kernel.h"

#define TMP102_ADDRESS 0x48u
#define TMP102_TEMPERATURE 0x00u
#define TMP102_FRAME_BYTES 2u
#define TMP102_EM_MASK 1u
#define TMP102_SIGN_MASK 0x8000u
#define TMP102_EXTENDED_SHIFT 3u
#define TMP102_NORMAL_SHIFT 4u
#define TMP102_TIMEOUT_TICKS 20u
#define TMP102_STARTUP_TICKS 500u

SsResult Tmp102_WaitFirstSample(void)
{
    return ss_kernel_time_sleep(TMP102_STARTUP_TICKS);
}

static Tmp102ReadResult Tmp102_Start(Tmp102Reader *reader)
{
    SsBusRequest request = {
        .tx_length = 1u,
        .rx_length = TMP102_FRAME_BYTES,
        .data = {TMP102_TEMPERATURE}
    };
    reader->transport = ss_driver_i2c_start(reader->bus, TMP102_ADDRESS,
                                             &request, TMP102_TIMEOUT_TICKS);
    if (reader->transport != SS_OK)
    {
        return TMP102_TRANSPORT_ERROR;
    }
    reader->generation = request.generation;
    return TMP102_PENDING;
}

static Tmp102ReadResult Tmp102_Decode(const SsDriverPacket *packet, int16_t *sixteenths)
{
    if (packet->length != TMP102_FRAME_BYTES)
    {
        return TMP102_BAD_FRAME;
    }
    const uint32_t raw = ((uint32_t)packet->data[0] << 8u) | packet->data[1];
    const uint32_t extended = raw & TMP102_EM_MASK;
    const uint32_t shift = (extended != 0u) ? TMP102_EXTENDED_SHIFT : TMP102_NORMAL_SHIFT;
    const uint32_t unused = (1u << shift) - 1u;
    if ((raw & unused) != extended)
    {
        return TMP102_BAD_FRAME;
    }
    /* Unsigned shift and a representable signed subtraction handle both
     * 12-bit and 13-bit two's complement without shifting a negative value. */
    int32_t sample = (int32_t)(raw >> shift);
    if ((raw & TMP102_SIGN_MASK) != 0u)
    {
        sample -= (int32_t)((UINT32_C(1) << 16u) >> shift);
    }
    *sixteenths = (int16_t)sample;
    return TMP102_READY;
}

Tmp102ReadResult Tmp102_TryRead(Tmp102Reader *reader, int16_t *sixteenths)
{
    if (reader == NULL || sixteenths == NULL)
    {
        return TMP102_INVALID;
    }
    if (reader->generation == 0u)
    {
        return Tmp102_Start(reader);
    }

    SsDriverPacket packet;
    reader->transport = ss_driver_bus_poll_try(reader->bus, reader->generation, &packet);
    if (reader->transport == SS_WOULD_BLOCK)
    {
        return TMP102_PENDING;
    }
    if (reader->transport == SS_OK)
    {
        reader->generation = 0u;
        return Tmp102_Decode(&packet, sixteenths);
    }
    if (reader->transport == SS_IO || reader->transport == SS_TIMEOUT ||
        reader->transport == SS_STALE)
    {
        reader->generation = 0u;
    }
    return TMP102_TRANSPORT_ERROR;
}

SsResult Tmp102_Cancel(Tmp102Reader *reader)
{
    if (reader == NULL)
    {
        return SS_INVALID;
    }
    if (reader->generation == 0u)
    {
        return SS_STATE;
    }
    const SsResult result = ss_driver_bus_cancel(reader->bus, reader->generation);
    if (result == SS_OK || result == SS_TIMEOUT || result == SS_STALE)
    {
        reader->generation = 0u;
    }
    return result;
}
