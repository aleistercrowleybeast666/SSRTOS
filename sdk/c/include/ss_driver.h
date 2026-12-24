#ifndef __SS_DRIVER_H
#define __SS_DRIVER_H

#include "ss_core.h"
#define SS_DRIVER_DMA_DONE UINT32_C(0x80000000)
#define SS_DRIVER_DMA_MAX_BYTES 64u
#define SS_DRIVER_PACKET_BYTES 64u

typedef enum
{
    SS_TIMER_PERIOD_US = 0,
    SS_TIMER_PULSE_US = 1,
    SS_TIMER_RUNNING = 2,
    SS_TIMER_COMPARED = 3,
    SS_TIMER_UPDATED = 4
} SsTimerField;

typedef struct
{
    uint32_t length;
    uint8_t data[64];
} SsCanFdPayload;

/* Stack records, little-endian u32 fields. Start copies tx_length bytes
 * and writes generation only on success. No application pointer is saved. */
typedef struct
{
    uint32_t tx_length;
    uint32_t rx_length;
    uint32_t generation;
    uint8_t data[SS_DRIVER_PACKET_BYTES];
} SsBusRequest;

/* Extended frames use independent stack records, one generation and deadline.
 * The sizes count bytes even when each hardware word spans several bytes. */
typedef struct
{
    uint32_t tx_length;
    uint32_t rx_length;
    uint32_t generation;
} SsBusFrameRequest;

typedef struct
{
    uint32_t offset;
    uint32_t length;
    uint8_t data[SS_DRIVER_PACKET_BYTES];
} SsBusFrameWrite;

typedef struct
{
    uint32_t offset;
    uint32_t total;
    uint32_t length;
    uint8_t data[SS_DRIVER_PACKET_BYTES];
} SsBusFrameReply;

typedef enum
{
    SS_DMA2D_FILL = 0,
    SS_DMA2D_COPY = 1,
    SS_DMA2D_UPLOAD = 2,
    SS_DMA2D_READ = 3
} SsDma2dCommand;

/* RGB565, coordinates and dimensions in pixels. Zero unused fields.
 * Stack only. Initialize ownership with a full FILL. COPY cannot overlap.
 * UPLOAD accepts one row of up to 24 pixels. READ returns up to 32
 * pixels in one row as little-endian pairs via ss_driver_bus_poll_try. */
typedef struct
{
    uint32_t generation;
    uint16_t x;
    uint16_t y;
    uint16_t width;
    uint16_t height;
    uint16_t source_x;
    uint16_t source_y;
    uint16_t color;
    uint16_t reserved;
    uint16_t pixels[24];
} SsDma2dRequest;

typedef struct
{
    uint32_t length;
    uint8_t data[SS_DRIVER_PACKET_BYTES];
} SsDriverPacket;

#ifdef __cplusplus
static_assert(sizeof(SsBusRequest) == 76 && sizeof(SsDriverPacket) == 68 &&
    sizeof(SsBusFrameRequest) == 12 && sizeof(SsBusFrameWrite) == 72 &&
    sizeof(SsBusFrameReply) == 76, "SSRTOS bus ABI");
#else
_Static_assert(sizeof(SsBusRequest) == 76 && sizeof(SsDriverPacket) == 68 &&
    sizeof(SsBusFrameRequest) == 12 && sizeof(SsBusFrameWrite) == 72 &&
    sizeof(SsBusFrameReply) == 76, "SSRTOS bus ABI");
#endif

#ifdef __cplusplus
extern "C" {
#endif
/* Full-speed device. Endpoint addresses include bit 7 for IN.
 * All records and output words must live on the current thread stack. */
typedef enum
{
    SS_USB_ATTACH = 1,
    SS_USB_DETACH = 2,
    SS_USB_BUS_RESET = 3,
    SS_USB_SET_ADDRESS = 4,
    SS_USB_CONFIGURE = 5,
    SS_USB_STALL = 6,
    SS_USB_UNSTALL = 7,
    SS_USB_STALLED = 8,
    SS_USB_POLL = 9,
    SS_USB_SUSPEND = 10,
    SS_USB_RESUME = 11
} SsUsbCommand;
#define SS_USB_DATA_OUT UINT32_C(0x05)
#define SS_USB_IN_COMPLETE UINT32_C(0x0700)
#define SS_USB_SETUP UINT32_C(0x010000)
#define SS_USB_RESET UINT32_C(0x01000000)
#define SS_USB_SUSPENDED UINT32_C(0x02000000)
#define SS_USB_RESUMED UINT32_C(0x04000000)
/* flags: 0 one-shot, 1 periodic, 2 notify, 3 periodic and notify.
 * The notification bit is a hint only. Take the actual events separately. */
#define SS_LPTIM_PERIODIC UINT32_C(1)
#define SS_LPTIM_NOTIFY UINT32_C(2)
#define SS_LPTIM_NOTE (UINT32_C(1) << 30)
typedef struct {
    uint32_t input_hz, prescaler, minimum_periodic, default_counts;
    uint32_t state, counts, counter, events;
} SsLptimSample;
SsResult ss_driver_lptim_start(SsId id, uint32_t counts, uint32_t flags, uint32_t timeout_ticks);
SsResult ss_driver_lptim_sample(SsId id, SsLptimSample *sample);
SsResult ss_driver_lptim_take(SsId id, uint32_t *events);
SsResult ss_driver_lptim_cancel(SsId id);

SsResult ss_driver_usb_control(SsId id, SsUsbCommand command, uint32_t argument, uint32_t *value);
SsResult ss_driver_usb_write_try(SsId id, uint32_t address, const SsDriverPacket *packet);
SsResult ss_driver_usb_read_try(SsId id, uint32_t address, uint32_t capacity, SsDriverPacket *packet);
/* First call arms an EXTI input and returns SS_WOULD_BLOCK. A successful
 * call consumes the latched ISR sample and rearms that input. */
SsResult ss_driver_gpio_edge_try(SsId id, uint32_t pin, uint32_t *level);
SsResult ss_driver_gpio_read(SsId id, uint32_t pin, uint32_t *level);
SsResult ss_driver_gpio_write(SsId id, uint32_t pin, uint32_t level);
/* Polling uses the configured 7/8/9 data bits. IRQ packet mode is byte-oriented. */
SsResult ss_driver_uart_send_try(SsId id, uint32_t byte);
SsResult ss_driver_uart_receive_try(SsId id, uint32_t *byte);
/* rx_irq=1 returns buffered bytes. dma_circular=1 delivers up to one
 * complete 32-byte half or a short IDLE tail. Nine-bit circular data
 * uses little-endian pairs. Check for overflow. Output is a stack object. */
SsResult ss_driver_uart_read_try(SsId id, SsDriverPacket *packet);
/* Stepped controllers. Timeout is 1..tick_hz ticks. SPI uses up to
 * 64 bytes per direction and CS 0..7 (hardware NSS only CS 0). I2C uses
 * unshifted 7- or 10-bit addresses per controller. Write, read or write
 * plus repeated START read, 0..64 bytes per direction. */
/* Full duplex uses equal TX and RX byte counts. Single-wire requests
 * specify one direction. Each 4..8/9..16/17..32-bit frame occupies
 * 1/2/4 little-endian bytes respectively. Zero unused upper bits. */
SsResult ss_driver_spi_start(SsId id, uint32_t cs, SsBusRequest *request, SsTick timeout);
SsResult ss_driver_i2c_start(SsId id, uint32_t address, SsBusRequest *request, SsTick timeout);
/* Optional DMA UART, endpoint 0. TX only, RX only or simultaneous.
 * IDLE may complete with a nonempty prefix of the requested RX count.
 * In circular RX mode this call accepts TX only. Use even byte counts
 * and little-endian pairs for nine data bits, with upper seven bits zero. */
SsResult ss_driver_uart_dma_start(SsId id, uint32_t endpoint, SsBusRequest *request, SsTick timeout);
/* command is an SsDma2dCommand. Use the returned generation for poll/cancel. */
SsResult ss_driver_dma2d_start(SsId id, uint32_t command, SsDma2dRequest *request, SsTick timeout);
/* event_irq UART, endpoint 0. TX plus RX limit <= 64 bytes. Nine-bit
 * data uses little-endian pairs. With idle=1 RX may complete early with
 * a nonempty prefix. Completion includes the last TX stop bit. */
SsResult ss_driver_uart_irq_start(SsId id, uint32_t endpoint, SsBusRequest *request, SsTick timeout);
/* Acquire the static ADC sequence, then poll for little-endian uint16_t
 * codes in pin order, optionally followed by the internal reference. */
SsResult ss_driver_adc_scan_start(SsId id, SsTick timeout, uint32_t *generation);
/* UTC 2000..2099. Set is asynchronous. Only the submitting thread consumes
 * completion. A successful submission does not mean time was written. */
SsResult ss_driver_rtc_read_try(SsId id, uint32_t *unix_seconds);
SsResult ss_driver_rtc_set_start(SsId id, uint32_t unix_seconds);
SsResult ss_driver_rtc_set_status(SsId id);
/* Status is IWDG_SR[2:0] or WWDG_CR[7:0]. Manual refresh is Standard-only. */
SsResult ss_driver_watchdog_status(SsId id, uint32_t *status);
SsResult ss_driver_watchdog_refresh_try(SsId id);
/* Explicit single-master I2C bus clear. Requires exclusive Manage at 0.
 * Poll on successive ticks. No more than nine open-drain recovery clocks. */
SsResult ss_driver_i2c_recover_start(SsId id, SsTick timeout, uint32_t *generation);
/* Poll from the issuing thread. SS_WOULD_BLOCK advances at most one bus
 * event. Only SS_OK writes length and that many received bytes. */
SsResult ss_driver_bus_poll_try(SsId id, uint32_t generation, SsDriverPacket *packet);
SsResult ss_driver_bus_cancel(SsId id, uint32_t generation);
/* Requires frame_bytes. Endpoint is SPI CS, unshifted I2C address or UART 0.
 * Upload sequential chunks (1..64 bytes, first offset zero). The last chunk
 * launches the transaction. RX-only frames launch at start. Use the same
 * thread for all calls. Retain the generation until drained or cancelled.
 * Read SS_OK while offset + length < total. SS_WOULD_BLOCK means pending.
 * A completed write-only frame returns one zero-length SS_OK reply. */
SsResult ss_driver_bus_frame_start(SsId id, uint32_t endpoint, SsBusFrameRequest *request, SsTick timeout);
SsResult ss_driver_bus_frame_write(SsId id, uint32_t generation, const SsBusFrameWrite *part);
SsResult ss_driver_bus_frame_read_try(SsId id, uint32_t generation, SsBusFrameReply *part);
SsResult ss_driver_spi_transfer(SsId id, uint32_t cs, uint32_t tx, uint32_t *rx);
SsResult ss_driver_spi_transfer_word(SsId id, uint32_t cs, uint32_t tx, uint32_t *rx);
SsResult ss_driver_i2c_read(SsId id, uint32_t address, uint32_t reg, uint32_t *value);
SsResult ss_driver_i2c_write(SsId id, uint32_t address, uint32_t reg, uint32_t value);
/* Ticketed CAN. Bit 31 selects the extended ID namespace. RX reports ESI.
 * Stack buffers only, copied synchronously. No pointers survive a call. */
#define SS_CAN_EXTENDED UINT32_C(0x80000000)
#define SS_CAN_FD 1u
#define SS_CAN_BRS 2u
#define SS_CAN_ESI 4u

typedef struct
{
    uint32_t id;
    uint8_t length;
    uint8_t flags;
    uint16_t reserved;
    uint8_t data[64];
} SsCanFrame;

typedef enum
{
    SS_CAN_PENDING = 0,
    SS_CAN_SENT = 1,
    SS_CAN_ARBITRATION_LOST = 2,
    SS_CAN_TX_ERROR = 3,
    SS_CAN_CANCELLED = 4,
    SS_CAN_TIMEOUT = 5,
    SS_CAN_BUS_OFF = 6,
    SS_CAN_DISTURBED = 7,
    SS_CAN_CANCELLING = 8,
    SS_CAN_ISOLATED = 9,
    SS_CAN_RETRYING = 10
} SsCanTxState;

typedef struct
{
    uint32_t state;
    uint32_t submissions;
    uint32_t mailbox;
    uint32_t abort_cause;
} SsCanTxStatus;

typedef struct
{
    uint32_t flags; /* warning, passive, bus off, FIFO 0/1 loss, isolated, stopped */
    uint32_t pending_mask;
    uint32_t fifo0;
    uint32_t fifo1;
    uint32_t tx_error_count;
    uint32_t rx_error_count;
    uint32_t last_error;
    uint32_t protocol_status;
} SsCanDiagnostics;

/* SS_OK means submitted. Zero timeout selects the configured maximum.
 * The owner thread consumes terminal status once. Sent does not imply a
 * peer application read the frame. A cancellation can race a successful TX. */
SsResult ss_driver_can_submit_try(SsId id, const SsCanFrame *frame, uint32_t timeout_ticks, uint32_t *ticket);
SsResult ss_driver_can_status(SsId id, uint32_t ticket, SsCanTxStatus *status);
SsResult ss_driver_can_cancel(SsId id, uint32_t ticket);
SsResult ss_driver_can_read_try(SsId id, uint32_t fifo, SsCanFrame *frame);
SsResult ss_driver_can_diagnostics(SsId id, SsCanDiagnostics *diagnostics);
SsResult ss_driver_can_recover(SsId id);

SsResult ss_driver_can_send(SsId id, uint32_t frame_id, uint32_t data);
SsResult ss_driver_can_receive_try(SsId id, uint32_t frame_id, uint32_t *data);
/* 11-bit identifier. Payloads are copied during the call. Stack objects only.
 * Valid lengths are 0 through 8, 12, 16, 20, 24, 32, 48 and 64. */
SsResult ss_driver_fdcan_send_try(SsId id, uint32_t frame_id, const uint8_t *data, uint32_t length);
SsResult ss_driver_fdcan_receive_try(SsId id, uint32_t frame_id, SsCanFdPayload *payload);
SsResult ss_driver_pwm_write(SsId id, uint32_t channel, uint32_t pulse_us);
/* Protected or stepped=1 starts one conversion, then returns SS_WOULD_BLOCK.
 * Retry on the same thread/channel. Only SS_OK publishes a sample. */
SsResult ss_driver_adc_read(SsId id, uint32_t channel, uint32_t *value);
/* LIN sends a break request and consumes one latched break flag.
 * TX completion reflects the local shift register, not the peer or DE hold. */
SsResult ss_driver_uart_lin_send_break_try(SsId id);
SsResult ss_driver_uart_lin_take_break_try(SsId id);
SsResult ss_driver_uart_tx_complete_try(SsId id);
SsResult ss_driver_dac_write(SsId id, uint32_t channel, uint32_t value);
/* Two 12-bit codes, written together. Requires both channel write grants. */
SsResult ss_driver_dac_write_pair(SsId id, uint32_t first, uint32_t second);
/* For routed timers use channel 1..4. Capture consumes the CCR flag.
 * SS_OVERFLOW reports lost captures without publishing a new sample. */
SsResult ss_driver_timer_capture_try(SsId id, uint32_t channel, uint32_t *value);
SsResult ss_driver_timer_read(SsId id, uint32_t *counter);
/* Internal compare only. Configuration and reset leave the counter paused. */
SsResult ss_driver_timer_configure(SsId id, uint32_t period_us);
SsResult ss_driver_timer_run(SsId id, uint32_t running);
SsResult ss_driver_timer_reset(SsId id);
SsResult ss_driver_timer_query(SsId id, SsTimerField field, uint32_t *value);
/* Standard flat memory only. Use aligned byte offsets, one exclusive owner.
 * window accepts a stack record {offset, bytes} and returns {base, bytes}. */
#define SS_SDRAM_READ UINT32_C(1)
#define SS_SDRAM_WRITE UINT32_C(2)
SsResult ss_driver_sdram_window(SsId id, uint32_t rights, SsRegion *range);
SsResult ss_driver_sdram_read_word(SsId id, uint32_t offset, uint32_t *value);
SsResult ss_driver_sdram_write_word(SsId id, uint32_t offset, uint32_t value);
/* Internal data partition. All addresses are absolute. Transfer buffers
 * must be aligned words on the calling thread's stack. A successful start
 * only submits one operation. Poll complete_try until a terminal result. */
typedef struct {
    uint32_t start, bytes, erase_bytes, program_bytes, rww;
} SsFlashLayout;
SsResult ss_driver_flash_layout(SsId id, SsFlashLayout *layout);
SsResult ss_driver_flash_data_read(SsId id, uint32_t address, uint32_t *value);
SsResult ss_driver_flash_erase_start(SsId id, uint32_t address);
SsResult ss_driver_flash_program_start(SsId id, uint32_t address, const uint32_t *data, uint32_t words);
SsResult ss_driver_flash_complete_try(SsId id);
SsResult ss_driver_flash_read(SsId id, uint32_t address, uint32_t *value);
/* Index 0 is the 24-bit JEDEC ID, manufacturer first in bits 23:16.
 * Indices 1..64 select little-endian SFDP words at (index - 1) * 4. */
SsResult ss_driver_qspi_identify(SsId id, uint32_t index, uint32_t *value);
/* Repeat the same request on SS_WOULD_BLOCK. Only SS_OK writes the entire
 * 512-byte block to the current thread's stack. No pointer is retained. */
SsResult ss_driver_sd_read_try(SsId id, uint32_t lba, uint8_t block[512]);
SsResult ss_driver_sdio_command(SsId id, uint32_t index, uint32_t arg, uint32_t *response);
SsResult ss_driver_uart_transmit_async(SsId id, const uint8_t *data, uint32_t bytes, SsTick timeout);
SsResult ss_driver_uart_completion_try(SsId id);
#ifdef __cplusplus
}
#endif
#endif
