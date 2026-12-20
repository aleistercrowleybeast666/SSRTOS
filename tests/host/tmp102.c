/* Host model for the customer C ABI. No MCU or sensor is accessed. */
#include "tmp102.h"
#include "ss_driver.h"
#include "ss_kernel.h"

#include <assert.h>
#include <stdio.h>

#define TEST_BUS 7u
#define TEST_SENTINEL INT16_MAX

typedef struct
{
    SsResult start;
    SsResult poll;
    SsResult cancel;
    SsResult sleep;
    uint32_t active;
    uint32_t generation;
    uint32_t length;
    uint16_t raw;
} FakeTransport;

static FakeTransport s_bus;

SsResult ss_kernel_time_sleep(SsTick ticks)
{
    assert(ticks == 500u);
    return s_bus.sleep;
}

SsResult ss_driver_i2c_start(SsId id, uint32_t address, SsBusRequest *request, SsTick timeout)
{
    assert(id == TEST_BUS && address == 0x48u && timeout == 20u);
    assert(request != NULL && request->tx_length == 1u && request->rx_length == 2u);
    assert(request->data[0] == 0u && request->generation == 0u);
    assert(s_bus.active == 0u);
    if (s_bus.start == SS_OK)
    {
        ++s_bus.generation;
        request->generation = s_bus.generation;
        s_bus.active = s_bus.generation;
    }
    return s_bus.start;
}

SsResult ss_driver_bus_poll_try(SsId id, uint32_t generation, SsDriverPacket *packet)
{
    assert(id == TEST_BUS && generation != 0u && generation == s_bus.active);
    if (s_bus.poll == SS_OK)
    {
        packet->length = s_bus.length;
        packet->data[0] = (uint8_t)(s_bus.raw >> 8u);
        packet->data[1] = (uint8_t)s_bus.raw;
    }
    if (s_bus.poll == SS_OK || s_bus.poll == SS_STALE ||
        s_bus.poll == SS_TIMEOUT || s_bus.poll == SS_IO)
    {
        s_bus.active = 0u;
    }
    return s_bus.poll;
}

SsResult ss_driver_bus_cancel(SsId id, uint32_t generation)
{
    assert(id == TEST_BUS && generation != 0u && generation == s_bus.active);
    if (s_bus.cancel == SS_OK || s_bus.cancel == SS_TIMEOUT || s_bus.cancel == SS_STALE)
    {
        s_bus.active = 0u;
    }
    return s_bus.cancel;
}

static void Reader_Begin(Tmp102Reader *reader)
{
    int16_t sample = TEST_SENTINEL;
    assert(Tmp102_TryRead(reader, &sample) == TMP102_PENDING);
    assert(reader->generation == s_bus.active && reader->generation != 0u);
    assert(reader->transport == SS_OK && sample == TEST_SENTINEL);
}

static void Reader_ExerciseFrames(void)
{
    Tmp102Reader reader = {.bus = TEST_BUS};
    unsigned normal = 0u;
    unsigned extended = 0u;
    unsigned malformed = 0u;
    s_bus.length = 2u;

    /* Independent oracle: table 6-9 allows nibbles x0 or x1/x9 only.
     * Sign extend the whole frame first. Divide only exact multiples. */
    for (uint32_t frame = 0u; frame <= UINT16_MAX; ++frame)
    {
        int16_t sample = TEST_SENTINEL;
        s_bus.raw = (uint16_t)frame;
        Reader_Begin(&reader);
        const Tmp102ReadResult result = Tmp102_TryRead(&reader, &sample);
        assert(reader.generation == 0u && reader.transport == SS_OK);
        const int32_t signed_word = frame < 32768u ? (int32_t)frame : (int32_t)frame - 65536;
        switch (frame % 16u)
        {
            case 0u:
                assert(result == TMP102_READY && sample == signed_word / 16);
                ++normal;
                break;
            case 1u:
            case 9u:
                assert(result == TMP102_READY && sample == (signed_word - 1) / 8);
                ++extended;
                break;
            default:
                assert(result == TMP102_BAD_FRAME && sample == TEST_SENTINEL);
                ++malformed;
                break;
        }
    }
    assert(normal == 4096u && extended == 8192u && malformed == 53248u);
    printf("PASS %u normal, %u extended and %u malformed TMP102 frames\n", normal, extended, malformed);
}

static void Reader_ExerciseErrors(void)
{
    Tmp102Reader reader = {.bus = TEST_BUS};
    int16_t sample = TEST_SENTINEL;
    assert(Tmp102_TryRead(NULL, &sample) == TMP102_INVALID);
    assert(Tmp102_TryRead(&reader, NULL) == TMP102_INVALID);
    assert(Tmp102_Cancel(NULL) == SS_INVALID);
    assert(Tmp102_Cancel(&reader) == SS_STATE);
    assert(Tmp102_WaitFirstSample() == SS_OK);
    s_bus.sleep = SS_CONTEXT;
    assert(Tmp102_WaitFirstSample() == SS_CONTEXT);

    s_bus.start = SS_DENIED;
    assert(Tmp102_TryRead(&reader, &sample) == TMP102_TRANSPORT_ERROR);
    assert(reader.generation == 0u && reader.transport == SS_DENIED);
    s_bus.start = SS_OK;

    const SsResult ended[] = {SS_STALE, SS_TIMEOUT, SS_IO};
    for (size_t i = 0u; i < sizeof(ended) / sizeof(ended[0]); ++i)
    {
        Reader_Begin(&reader);
        s_bus.poll = SS_WOULD_BLOCK;
        assert(Tmp102_TryRead(&reader, &sample) == TMP102_PENDING);
        assert(reader.generation == s_bus.active && reader.transport == SS_WOULD_BLOCK);
        s_bus.poll = ended[i];
        assert(Tmp102_TryRead(&reader, &sample) == TMP102_TRANSPORT_ERROR);
        assert(reader.generation == 0u && reader.transport == ended[i]);
        assert(sample == TEST_SENTINEL);
    }

    const SsResult cancelled[] = {SS_OK, SS_TIMEOUT, SS_STALE};
    for (size_t i = 0u; i < sizeof(cancelled) / sizeof(cancelled[0]); ++i)
    {
        Reader_Begin(&reader);
        const uint32_t pending = reader.generation;
        s_bus.poll = SS_BUSY;
        assert(Tmp102_TryRead(&reader, &sample) == TMP102_TRANSPORT_ERROR);
        assert(reader.transport == SS_BUSY && reader.generation == pending);
        s_bus.cancel = SS_BUSY;
        assert(Tmp102_Cancel(&reader) == SS_BUSY && reader.generation == pending);
        s_bus.cancel = cancelled[i];
        assert(Tmp102_Cancel(&reader) == cancelled[i] && reader.generation == 0u);
        assert(Tmp102_Cancel(&reader) == SS_STATE);
    }
    s_bus.poll = SS_OK;
    for (uint32_t len = 0u; len <= SS_DRIVER_PACKET_BYTES; ++len)
    {
        if (len != 2u)
        {
            s_bus.length = len;
            Reader_Begin(&reader);
            assert(Tmp102_TryRead(&reader, &sample) == TMP102_BAD_FRAME);
            assert(reader.generation == 0u && sample == TEST_SENTINEL);
        }
    }
    puts("PASS pending, denial, timeout, cancellation, retained tickets and 64 invalid lengths");
}

int main(void)
{
    Reader_ExerciseErrors();
    Reader_ExerciseFrames();
    return 0;
}
