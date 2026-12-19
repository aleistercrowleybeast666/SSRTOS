/* A C requester and a Rust responder share one application. No pins.
 * Check the receiver's result before allowing the producer to send again. */
#include "ss_config.h"
#include "ss_kernel.h"
#include "ss_comm.h"
#include "ss_test.h"

typedef struct
{
    uint32_t magic;
    uint32_t version;
    uint32_t failure;
    uint32_t rounds;
    uint32_t ticks;
    uint32_t sources;
    uint32_t checks;
    uint32_t commit;
} FramesReport;

static volatile FramesReport s_frames_report;

static _Noreturn void Frames_Fail(uint32_t code)
{
    s_frames_report.failure = code;
#if SS_SIMULATION
    ss_arch_simulation_end(code);
#else
    for (;;) { (void)ss_kernel_time_sleep(1000u); }
#endif
}

static void Frames_CheckBoundaries(void)
{
    uint8_t data[8] = {1u, 2u, 3u, 4u, 5u, 6u, 7u, 8u};
    uint8_t out[8] = {0};
    uint32_t n = 0u;
    uint32_t ready = 0u;
    const uint32_t start = ss_kernel_time_now();
    if (ss_comm_waitset_wait(SS_IPC_REPLY, &ready, 2u) != SS_TIMEOUT ||
        ss_kernel_time_now() - start < 2u || ready != 0u ||
        ss_comm_waitset_wait(SS_IPC_REPLY, &ready, 0u) != SS_WOULD_BLOCK)
    {
        Frames_Fail(1u);
    }
    if (ss_comm_stream_read_try(SS_IPC_BYTES, out, 0u, &n) != SS_INVALID ||
        ss_comm_stream_write_try(SS_IPC_BYTES, data, SS_COMM_MAX_BYTES + 1u, &n) != SS_INVALID ||
        ss_comm_stream_read_try(SS_IPC_BYTES, out, 8u, &n) != SS_EMPTY ||
        ss_comm_message_receive_try(SS_IPC_PACKET, out, 8u, &n) != SS_EMPTY ||
        ss_comm_stream_write_try(SS_IPC_BYTES, (const uint8_t *)&n, 4u, &n) != SS_DENIED ||
        ss_comm_message_send_try(SS_IPC_PACKET, NULL, 1u) != SS_DENIED ||
        ss_comm_waitset_wait(SS_IPC_REPLY, NULL, 0u) != SS_DENIED ||
        ss_comm_stream_read_try(SS_IPC_PACKET, out, 8u, &n) != SS_INVALID)
    {
        Frames_Fail(2u);
    }
    if (ss_comm_stream_write_try(SS_IPC_BYTES, data, 8u, &n) != SS_OK || n != 7u ||
        ss_comm_stream_write_try(SS_IPC_BYTES, data, 1u, &n) != SS_FULL || n != 0u ||
        ss_comm_message_send_try(SS_IPC_PACKET, data, 5u) != SS_OK ||
        ss_comm_message_send_try(SS_IPC_PACKET, data, 5u) != SS_FULL ||
        ss_comm_event_post(SS_IPC_FLAGS, 1u) != SS_OK ||
        ss_comm_queue_send(SS_IPC_MAIL, 42u, 0u) != SS_OK ||
        ss_comm_semaphore_give(SS_IPC_TOKEN) != SS_OK)
    {
        Frames_Fail(3u);
    }
    if (ss_comm_waitset_wait(SS_IPC_REPLY, &ready, 0u) != SS_OK || ready != 31u ||
        ss_comm_waitset_wait(SS_IPC_REPLY, &ready, 0u) != SS_OK || ready != 31u ||
        ss_comm_message_receive_try(SS_IPC_PACKET, out, 4u, &n) != SS_OVERFLOW ||
        n != 5u || out[0] != 0u ||
        ss_comm_message_receive_try(SS_IPC_PACKET, out, 8u, &n) != SS_OK ||
        n != 5u || out[4] != 5u ||
        ss_comm_stream_read_try(SS_IPC_BYTES, out, 8u, &n) != SS_OK ||
        n != 7u || out[0] != 1u || out[6] != 7u ||
        ss_comm_event_clear(SS_IPC_FLAGS, 1u) != SS_OK ||
        ss_comm_queue_receive(SS_IPC_MAIL, &n, 0u) != SS_OK || n != 42u ||
        ss_comm_semaphore_take(SS_IPC_TOKEN, 0u) != SS_OK ||
        ss_comm_waitset_wait(SS_IPC_REPLY, &ready, 0u) != SS_WOULD_BLOCK || ready != 0u)
    {
        Frames_Fail(4u);
    }
}

static void Frames_Receive(uint32_t round)
{
    uint8_t out[8];
    uint32_t n = 0u;
    uint32_t ready = 0u;
    if (ss_comm_waitset_wait(SS_IPC_REPLY, &ready, 50u) != SS_OK ||
        ready != (UINT32_C(1) << (round % 5u)))
    {
        Frames_Fail(5u);
    }
    switch (ready)
    {
        case 1u:
            if (ss_comm_message_receive_try(SS_IPC_PACKET, out, 8u, &n) != SS_OK ||
                n != 5u || out[0] != (uint8_t)round || out[4] != 0x55u)
            {
                Frames_Fail(6u);
            }
            break;
        case 2u:
            if (ss_comm_stream_read_try(SS_IPC_BYTES, out, 8u, &n) != SS_OK ||
                n != 3u || out[0] != 'a' || out[1] != 'c' || out[2] != 'k')
            {
                Frames_Fail(7u);
            }
            break;
        case 4u:
            if (ss_comm_queue_receive(SS_IPC_MAIL, &n, 0u) != SS_OK || n != ~round)
            {
                Frames_Fail(8u);
            }
            break;
        case 8u:
            if (ss_comm_semaphore_take(SS_IPC_TOKEN, 0u) != SS_OK) { Frames_Fail(9u); }
            break;
        default:
            if (ss_comm_event_wait(SS_IPC_FLAGS, 3u, SS_COMM_EVENT_ALL | SS_COMM_EVENT_CONSUME, 0u) != SS_OK)
            {
                Frames_Fail(10u);
            }
            break;
    }
    s_frames_report.sources |= ready;
    if (ss_comm_waitset_wait(SS_IPC_REPLY, &ready, 0u) != SS_WOULD_BLOCK || ready != 0u)
    {
        Frames_Fail(11u);
    }
}

void Frames_Run(void)
{
    s_frames_report.magic = UINT32_C(0x53534259);
    s_frames_report.version = 1u;
    Frames_CheckBoundaries();
    for (uint32_t round = 0u; ; ++round)
    {
        uint8_t data[5] = {(uint8_t)round, (uint8_t)(round >> 8u),
                           (uint8_t)(round >> 16u), (uint8_t)(round >> 24u), 0x33u};
        uint32_t used = 0u;
        if (ss_comm_message_send_try(SS_IPC_REQUEST_PACKET, data, 5u) != SS_OK ||
            ss_comm_stream_write_try(SS_IPC_REQUEST_BYTES, data, 5u, &used) != SS_OK ||
            used != 5u || ss_comm_semaphore_give(SS_IPC_GO) != SS_OK)
        {
            Frames_Fail(12u);
        }
        Frames_Receive(round);
        s_frames_report.rounds = round + 1u;
        s_frames_report.ticks = ss_kernel_time_now();
        s_frames_report.checks = 0xffu;
        __asm__ volatile("dmb" ::: "memory");
        s_frames_report.commit = round + 1u;
#if SS_SIMULATION
        if (round == 299u) { ss_arch_simulation_end(0u); }
#endif
        if (ss_kernel_time_sleep(1u) != SS_OK) { Frames_Fail(13u); }
    }
}
