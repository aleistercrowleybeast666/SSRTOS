# C 与 Rust 接口索引

SDK 头文件有 165 个 C 入口，Rust 提供 171 个公开函数或方法，对应其中 156 个 C 入口。具体镜像按配置裁剪。生成的项目专属入口另计。
其中 9 个入口没有直接 Rust 包装器。具名存储可使用 [Rust 客户端和工作线程接口](STORAGE.md)。

索引直接读取声明和 Rust 包装器。方法使用完整限定名，通常可在句点后调用。参数、配额、权限、超时和错误语义见[接口说明](API.md)。名称对应关系不能证明 ABI 或函数行为等价。

## [ss_app.h](../sdk/c/include/ss_app.h)

|C 声明|Rust 包装器|
|---|---|
|`SsResult ss_app_port_write(SsId port, uint32_t value, SsDelivery *report);`|[`ss::app::write`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_port_read_try(SsId port, SsSample *value);`|[`ss::app::read`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_port_write_bytes(SsId port, const void *data, uint32_t bytes, SsDelivery *report);`|[`ss::app::write_bytes`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_port_read_bytes_try(SsId port, void *data, uint32_t bytes, SsRecordInfo *info);`|[`ss::app::read_bytes`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_port_wait(SsId port, SsTick timeout);`|[`ss::app::wait`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_port_reply(SsId port, uint32_t sequence, uint32_t value);`|[`ss::app::reply`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_port_collect_try(SsId port, SsSample *reply);`|[`ss::app::collect`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_start(SsId app);`|[`ss::app::start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_stop(SsId app);`|[`ss::app::stop`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_pause(SsId app);`|[`ss::app::pause`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_resume(SsId app);`|[`ss::app::resume`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_restart(SsId app);`|[`ss::app::restart`](../sdk/rust/src/lib.rs)|
|`SsResult ss_app_status(SsId app, SsAppStatus *status);`|[`ss::app::status`](../sdk/rust/src/lib.rs)|

## [ss_comm.h](../sdk/c/include/ss_comm.h)

|C 声明|Rust 包装器|
|---|---|
|`SsResult ss_comm_notify_send(SsId target, uint32_t bits);`|[`ss::notify`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_notify_wait(SsTick timeout);`|[`ss::wait`](../sdk/rust/src/lib.rs)|
|`uint32_t ss_comm_notify_take_try(void);`|[`ss::take`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_semaphore_take(SsId object, SsTick timeout);`|[`ss::comm::take`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_semaphore_give(SsId object);`|[`ss::comm::give`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_mutex_lock(SsId object, SsTick timeout);`|[`ss::comm::lock`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_mutex_unlock(SsId object);`|[`ss::comm::unlock`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_mutex_repair(SsId object);`|[`ss::comm::repair`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_queue_send(SsId object, uint32_t value, SsTick timeout);`|[`ss::comm::send`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_queue_receive(SsId object, uint32_t *value, SsTick timeout);`|[`ss::comm::receive`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_event_post(SsId object, uint32_t bits);`|[`ss::comm::post`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_event_wait(SsId object, uint32_t mask, uint32_t options, SsTick timeout);`|[`ss::comm::wait`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_event_clear(SsId object, uint32_t bits);`|[`ss::comm::clear`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_stream_write_try(SsId object, const uint8_t *data, uint32_t len, uint32_t *used);`|[`ss::comm::write_stream`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_stream_read_try(SsId object, uint8_t *data, uint32_t len, uint32_t *used);`|[`ss::comm::read_stream`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_message_send_try(SsId object, const uint8_t *data, uint32_t len);`|[`ss::comm::send_message`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_message_receive_try(SsId object, uint8_t *data, uint32_t len, uint32_t *used);`|[`ss::comm::receive_message`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_waitset_wait(SsId object, uint32_t *ready, SsTick timeout);`|[`ss::comm::wait_set`](../sdk/rust/src/lib.rs)|
|`SsResult ss_comm_pool_acquire_try(SsId object, SsBlockHandle *lease);`|[`ss::comm::Block::acquire`](../sdk/rust/src/block.rs)|
|`SsResult ss_comm_pool_view(SsId object, const SsBlockHandle *lease, SsBlockView *view);`|[`ss::comm::Block::bytes_mut`](../sdk/rust/src/block.rs)|
|`SsResult ss_comm_pool_send_try(SsId object, const SsBlockHandle *lease, SsId target);`|[`ss::comm::Block::send`](../sdk/rust/src/block.rs)|
|`SsResult ss_comm_pool_receive_try(SsId object, SsBlockHandle *lease);`|[`ss::comm::Block::receive`](../sdk/rust/src/block.rs)|
|`SsResult ss_comm_pool_release(SsId object, const SsBlockHandle *lease);`|[`ss::comm::Block::release`](../sdk/rust/src/block.rs)|

## [ss_diagnostics.h](../sdk/c/include/ss_diagnostics.h)

|C 声明|Rust 包装器|
|---|---|
|`SsDiagnosticResult ss_service_diagnostics_submit_try(SsDiagnosticLane lane, SsDiagnosticCounters *counters, uint32_t code, const void *data, uint32_t length);`|[`ss::storage::Lane::record_try`](../sdk/rust/src/storage.rs)|
|`SsDiagnosticResult ss_service_diagnostics_take_try(SsDiagnosticLane lane, SsDiagnosticRecord *record, SsRecordInfo *info);`|仅 C 直接入口|

## [ss_driver.h](../sdk/c/include/ss_driver.h)

|C 声明|Rust 包装器|
|---|---|
|`SsResult ss_driver_lptim_start(SsId id, uint32_t counts, uint32_t flags, uint32_t timeout_ticks);`|[`ss::driver::Device::lptim_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_lptim_sample(SsId id, SsLptimSample *sample);`|[`ss::driver::Device::lptim_sample`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_lptim_take(SsId id, uint32_t *events);`|[`ss::driver::Device::lptim_take`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_lptim_cancel(SsId id);`|[`ss::driver::Device::lptim_cancel`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_usb_control(SsId id, SsUsbCommand command, uint32_t argument, uint32_t *value);`|[`ss::driver::Device::usb_control`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_usb_write_try(SsId id, uint32_t address, const SsDriverPacket *packet);`|[`ss::driver::Device::usb_write_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_usb_read_try(SsId id, uint32_t address, uint32_t capacity, SsDriverPacket *packet);`|[`ss::driver::Device::usb_read_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_gpio_edge_try(SsId id, uint32_t pin, uint32_t *level);`|[`ss::driver::Device::gpio_edge_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_gpio_read(SsId id, uint32_t pin, uint32_t *level);`|[`ss::driver::Device::pin`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_gpio_write(SsId id, uint32_t pin, uint32_t level);`|[`ss::driver::Device::set_pin`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_uart_send_try(SsId id, uint32_t byte);`|[`ss::driver::Device::uart_send_word`](../sdk/rust/src/lib.rs)<br>[`ss::driver::Device::send_byte`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_uart_receive_try(SsId id, uint32_t *byte);`|[`ss::driver::Device::uart_receive_word`](../sdk/rust/src/lib.rs)<br>[`ss::driver::Device::receive_byte`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_uart_read_try(SsId id, SsDriverPacket *packet);`|[`ss::driver::Device::uart_read_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_spi_start(SsId id, uint32_t cs, SsBusRequest *request, SsTick timeout);`|[`ss::driver::Device::spi_start`](../sdk/rust/src/lib.rs)<br>[`ss::driver::Device::spi_exchange_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_i2c_start(SsId id, uint32_t address, SsBusRequest *request, SsTick timeout);`|[`ss::driver::Device::i2c_start`](../sdk/rust/src/lib.rs)<br>[`ss::driver::Device::i2c_start_at`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_uart_dma_start(SsId id, uint32_t endpoint, SsBusRequest *request, SsTick timeout);`|[`ss::driver::Device::uart_dma_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_dma2d_start(SsId id, uint32_t command, SsDma2dRequest *request, SsTick timeout);`|[`ss::driver::Device::dma2d_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_uart_irq_start(SsId id, uint32_t endpoint, SsBusRequest *request, SsTick timeout);`|[`ss::driver::Device::uart_irq_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_adc_scan_start(SsId id, SsTick timeout, uint32_t *generation);`|[`ss::driver::Device::adc_scan_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_rtc_read_try(SsId id, uint32_t *unix_seconds);`|[`ss::driver::Device::rtc_read_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_rtc_set_start(SsId id, uint32_t unix_seconds);`|[`ss::driver::Device::rtc_set_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_rtc_set_status(SsId id);`|[`ss::driver::Device::rtc_set_status`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_watchdog_status(SsId id, uint32_t *status);`|[`ss::driver::Device::watchdog_status`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_watchdog_refresh_try(SsId id);`|[`ss::driver::Device::watchdog_refresh_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_i2c_recover_start(SsId id, SsTick timeout, uint32_t *generation);`|[`ss::driver::Device::i2c_recover_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_bus_poll_try(SsId id, uint32_t generation, SsDriverPacket *packet);`|[`ss::driver::Device::bus_poll_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_bus_cancel(SsId id, uint32_t generation);`|[`ss::driver::Device::bus_cancel`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_bus_frame_start(SsId id, uint32_t endpoint, SsBusFrameRequest *request, SsTick timeout);`|[`ss::driver::Device::bus_frame_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_bus_frame_write(SsId id, uint32_t generation, const SsBusFrameWrite *part);`|[`ss::driver::Device::bus_frame_write`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_bus_frame_read_try(SsId id, uint32_t generation, SsBusFrameReply *part);`|[`ss::driver::Device::bus_frame_read_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_spi_transfer(SsId id, uint32_t cs, uint32_t tx, uint32_t *rx);`|[`ss::driver::Device::spi_byte`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_spi_transfer_word(SsId id, uint32_t cs, uint32_t tx, uint32_t *rx);`|[`ss::driver::Device::spi_word`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_i2c_read(SsId id, uint32_t address, uint32_t reg, uint32_t *value);`|[`ss::driver::Device::read_register`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_i2c_write(SsId id, uint32_t address, uint32_t reg, uint32_t value);`|[`ss::driver::Device::write_register`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_can_submit_try(SsId id, const SsCanFrame *frame, uint32_t timeout_ticks, uint32_t *ticket);`|[`ss::driver::Device::can_submit_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_can_status(SsId id, uint32_t ticket, SsCanTxStatus *status);`|[`ss::driver::Device::can_status`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_can_cancel(SsId id, uint32_t ticket);`|[`ss::driver::Device::can_cancel`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_can_read_try(SsId id, uint32_t fifo, SsCanFrame *frame);`|[`ss::driver::Device::can_read_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_can_diagnostics(SsId id, SsCanDiagnostics *diagnostics);`|[`ss::driver::Device::can_diagnostics`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_can_recover(SsId id);`|[`ss::driver::Device::can_recover`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_can_send(SsId id, uint32_t frame_id, uint32_t data);`|[`ss::driver::Device::can_send`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_can_receive_try(SsId id, uint32_t frame_id, uint32_t *data);`|[`ss::driver::Device::can_receive`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_fdcan_send_try(SsId id, uint32_t frame_id, const uint8_t *data, uint32_t length);`|[`ss::driver::Device::fdcan_send`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_fdcan_receive_try(SsId id, uint32_t frame_id, SsCanFdPayload *payload);`|[`ss::driver::Device::fdcan_receive`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_pwm_write(SsId id, uint32_t channel, uint32_t pulse_us);`|[`ss::driver::Device::pwm`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_adc_read(SsId id, uint32_t channel, uint32_t *value);`|[`ss::driver::Device::adc`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_uart_lin_send_break_try(SsId id);`|[`ss::driver::Device::lin_send_break_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_uart_lin_take_break_try(SsId id);`|[`ss::driver::Device::lin_take_break_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_uart_tx_complete_try(SsId id);`|[`ss::driver::Device::uart_tx_complete_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_dac_write(SsId id, uint32_t channel, uint32_t value);`|[`ss::driver::Device::dac`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_dac_write_pair(SsId id, uint32_t first, uint32_t second);`|[`ss::driver::Device::dac_pair`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_timer_capture_try(SsId id, uint32_t channel, uint32_t *value);`|[`ss::driver::Device::timer_capture_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_timer_read(SsId id, uint32_t *counter);`|[`ss::driver::Device::timer`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_timer_configure(SsId id, uint32_t period_us);`|[`ss::driver::Device::timer_configure`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_timer_run(SsId id, uint32_t running);`|[`ss::driver::Device::timer_run`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_timer_reset(SsId id);`|[`ss::driver::Device::timer_reset`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_timer_query(SsId id, SsTimerField field, uint32_t *value);`|[`ss::driver::Device::timer_query`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_sdram_window(SsId id, uint32_t rights, SsRegion *range);`|[`ss::driver::Device::sdram_window`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_sdram_read_word(SsId id, uint32_t offset, uint32_t *value);`|[`ss::driver::Device::sdram_read_word`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_sdram_write_word(SsId id, uint32_t offset, uint32_t value);`|[`ss::driver::Device::sdram_write_word`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_flash_layout(SsId id, SsFlashLayout *layout);`|[`ss::driver::Device::flash_layout`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_flash_data_read(SsId id, uint32_t address, uint32_t *value);`|[`ss::driver::Device::flash_data_read`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_flash_erase_start(SsId id, uint32_t address);`|[`ss::driver::Device::flash_erase_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_flash_program_start(SsId id, uint32_t address, const uint32_t *data, uint32_t words);`|[`ss::driver::Device::flash_program_start`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_flash_complete_try(SsId id);`|[`ss::driver::Device::flash_complete_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_flash_read(SsId id, uint32_t address, uint32_t *value);`|[`ss::driver::Device::flash_read`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_qspi_identify(SsId id, uint32_t index, uint32_t *value);`|[`ss::driver::Device::qspi_identify`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_sd_read_try(SsId id, uint32_t lba, uint8_t block[512]);`|[`ss::driver::Device::sd_read_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_sdio_command(SsId id, uint32_t index, uint32_t arg, uint32_t *response);`|[`ss::driver::Device::sdio_command`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_uart_transmit_async(SsId id, const uint8_t *data, uint32_t bytes, SsTick timeout);`|[`ss::driver::Device::transmit_async`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_uart_completion_try(SsId id);`|[`ss::driver::Device::completion_try`](../sdk/rust/src/lib.rs)|

## [ss_dynamic.h](../sdk/c/include/ss_dynamic.h)

|C 声明|Rust 包装器|
|---|---|
|`SsResult ss_app_heap_allocate(uint32_t bytes, SsAllocation *allocation);`|[`ss::dynamic::Allocation::allocate`](../sdk/rust/src/dynamic.rs)|
|`SsResult ss_app_heap_free(SsTicket ticket);`|[`ss::dynamic::Allocation::release`](../sdk/rust/src/dynamic.rs)|
|`SsResult ss_kernel_thread_create(SsId entry, uint32_t priority, SsTicket *ticket);`|[`ss::dynamic::Worker::create`](../sdk/rust/src/dynamic.rs)|
|`SsResult ss_kernel_thread_destroy(SsTicket ticket);`|[`ss::dynamic::Worker::destroy`](../sdk/rust/src/dynamic.rs)|
|`SsResult ss_comm_object_create(SsObjectKind kind, uint32_t parameter, SsTicket *ticket);`|[`ss::dynamic::Object::create`](../sdk/rust/src/dynamic.rs)|
|`SsResult ss_comm_object_destroy(SsTicket ticket);`|[`ss::dynamic::Object::destroy`](../sdk/rust/src/dynamic.rs)|
|`SsResult ss_comm_object_apply_try(SsTicket ticket, uint32_t operation, uint32_t argument, uint32_t *result);`|[`ss::dynamic::Object::apply_try`](../sdk/rust/src/dynamic.rs)|

## [ss_kernel.h](../sdk/c/include/ss_kernel.h)

|C 声明|Rust 包装器|
|---|---|
|`SsResult ss_kernel_job_complete(void);`|[`ss::complete`](../sdk/rust/src/lib.rs)|
|`SsResult ss_kernel_thread_budget(SsBudget *budget);`|[`ss::budget`](../sdk/rust/src/lib.rs)|
|`SsResult ss_kernel_thread_meter(SsMeter *meter);`|[`ss::meter`](../sdk/rust/src/lib.rs)|
|`SsTick ss_kernel_time_now(void);`|[`ss::now`](../sdk/rust/src/lib.rs)|
|`SsResult ss_kernel_time_sleep(SsTick ticks);`|[`ss::sleep`](../sdk/rust/src/lib.rs)|
|`SsResult ss_kernel_thread_yield(void);`|[`ss::yield_now`](../sdk/rust/src/lib.rs)|
|`SsId ss_kernel_thread_id(void);`|[`ss::thread_id`](../sdk/rust/src/lib.rs)|
|`void ss_kernel_thread_exit(void);`|[`ss::exit`](../sdk/rust/src/lib.rs)|

## [ss_media.h](../sdk/c/include/ss_media.h)

|C 声明|Rust 包装器|
|---|---|
|`SsResult ss_driver_media_try(SsId device, uint32_t code, uint32_t address, uint8_t *block);`|仅 C 直接入口|
|`SsResult ss_driver_nor_try(SsId device, uint32_t code, uint32_t address, uint8_t *buffer, uint32_t bytes);`|[`ss::driver::Device::nor_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_card_try(SsId device, uint32_t code, uint32_t first, uint32_t blocks, uint8_t *buffer);`|[`ss::driver::Device::card_try`](../sdk/rust/src/lib.rs)|
|`SsStorageResult ss_service_media_step(void *volume, SsStoragePhase phase, const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES]);`|仅 C 直接入口|

## [ss_protection.h](../sdk/c/include/ss_protection.h)

|C 声明|Rust 包装器|
|---|---|
|`SsResult ss_kernel_fault_read(uint32_t age, SsFault *out);`|[`ss::fault`](../sdk/rust/src/lib.rs)|
|`SsResult ss_driver_device_check(SsId device, uint32_t rights, uint32_t first, uint32_t last);`|[`ss::driver::Device::check`](../sdk/rust/src/lib.rs)|

## [ss_service.h](../sdk/c/include/ss_service.h)

|C 声明|Rust 包装器|
|---|---|
|`SsResult ss_service_debug_publish(void);`|[`ss::service::debug_publish`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_shell_execute(const char *line, char *out, uint32_t capacity);`|[`ss::service::shell_execute`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_shell_query(SsQuery kind, uint32_t index, SsSnapshot *out);`|[`ss::service::shell_query`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_shell_control(SsId target, SsControl control);`|[`ss::service::shell_control`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_log_write(uint32_t level, uint32_t code, uint32_t value);`|[`ss::service::log`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_log_level_set(uint32_t level);`|[`ss::service::set_log_level`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_log_read(SsId app, uint32_t age, SsRecord *out);`|[`ss::service::read_log`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_trace_enable(uint32_t enabled);`|[`ss::service::trace_enable`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_trace_read(uint32_t age, SsRecord *out);`|[`ss::service::trace_read`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_watchdog_feed(void);`|[`ss::service::feed`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_watchdog_status(uint32_t *mask);`|[`ss::service::alarms`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_work_submit(uint32_t key, SsTick delay, SsTick period, uint32_t filter);`|[`ss::service::submit`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_work_signal(uint32_t events);`|[`ss::service::signal`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_work_cancel(uint32_t key);`|[`ss::service::cancel`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_work_take_try(SsWork *work);`|[`ss::service::take`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_parameter_get(SsId id, uint32_t *value);`|[`ss::service::parameter`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_parameter_set(SsId id, uint32_t value);`|[`ss::service::set_parameter`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_command_submit_try(SsId id, uint32_t argument, uint32_t *ticket);`|[`ss::service::command_submit_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_command_take_try(SsCommand *command);`|[`ss::service::request`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_command_reply(uint32_t ticket, SsResult status, uint32_t value);`|[`ss::service::reply`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_command_collect_try(uint32_t ticket, SsResponse *response);`|[`ss::service::command_collect_try`](../sdk/rust/src/lib.rs)|
|`SsResult ss_service_fs_read(const char *name, uint32_t offset, uint8_t *out, uint32_t size);`|[`ss::service::fs_read`](../sdk/rust/src/lib.rs)|

## [ss_storage.h](../sdk/c/include/ss_storage.h)

|C 声明|Rust 包装器|
|---|---|
|`SsStorageResult ss_service_storage_open(SsStorageClient *client, SsStorageLink link);`|[`ss::storage::Client::open`](../sdk/rust/src/storage.rs)|
|`SsStorageResult ss_service_storage_submit_try(SsStorageClient *client, const SsStorageOp *op);`|[`ss::storage::Client::submit_try`](../sdk/rust/src/storage.rs)|
|`SsStorageResult ss_service_storage_collect_try(SsStorageClient *client, SsStorageReply *reply);`|[`ss::storage::Client::collect_try`](../sdk/rust/src/storage.rs)|
|`SsStorageResult ss_service_storage_cancel_try(SsStorageClient *client);`|[`ss::storage::Client::cancel_try`](../sdk/rust/src/storage.rs)|
|`SsStorageResult ss_service_storage_advance_try(SsStorageWorker *worker, SsStorageStep step, void *context);`|仅 C 直接入口|
|`SsStorageResult ss_service_storage_memory_step(void *context, SsStoragePhase phase, const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES]);`|仅 C 直接入口|
|`SsStorageResult ss_service_storage_serve_try(SsStorageServer *server, SsStorageTransfer transfer, void *context);`|仅 C 直接入口|
|`SsStorageResult ss_service_storage_memory(void *context, const SsStorageOp *op, uint8_t output[SS_STORAGE_BYTES]);`|仅 C 直接入口|

## [ss_store.h](../sdk/c/include/ss_store.h)

|C 声明|Rust 包装器|
|---|---|
|`uint8_t *ss_service_store_buffer(void);`|仅 C 直接入口|
|`SsStorageResult ss_service_store_advance_try(SsStorageStep step, void *context);`|[`ss::storage::advance_try`](../sdk/rust/src/storage.rs)<br>[`ss::storage::advance_media_try`](../sdk/rust/src/storage.rs)|
|`SsStorageResult ss_service_store_stats(uint32_t file, SsStoreStats *stats);`|[`ss::storage::stats`](../sdk/rust/src/storage.rs)|

## [ss_test.h](../sdk/c/include/ss_test.h)

|C 声明|Rust 包装器|
|---|---|
|`_Noreturn void ss_arch_simulation_end(uint32_t result);`|[`ss::finish_test`](../sdk/rust/src/lib.rs)|

## [ss_usb_cdc.h](../sdk/c/include/ss_usb_cdc.h)

|C 声明|Rust 包装器|
|---|---|
|`SsResult ss_service_usb_cdc_run(SsId id, uint16_t vid, uint16_t pid, SsCdcWork work, void *user);`|仅 C 直接入口|

## Rust 辅助方法

- [`ss::dynamic::Allocation::bytes_mut`](../sdk/rust/src/dynamic.rs) 独占借用已分配的应用私有字节区。释放后返回 STALE，不暴露对齐填充。
- [`ss::app::Sample::timestamp`](../sdk/rust/src/lib.rs) 将样本的两个 32 位时间字段拼成 64 位 tick，仅读本地数据，不触发调度。
- [`ss::app::RecordInfo::timestamp`](../sdk/rust/src/lib.rs) 把定长消息元数据的高低两个 32 位时间字段拼成 64 位 tick，不读取队列。
- [`ss::driver::CanFrame::new`](../sdk/rust/src/lib.rs) 复制至多 64 字节至本地帧。提交时另行检查 ID、DLC、标志及权限。
- [`ss::driver::CanFrame::bytes`](../sdk/rust/src/lib.rs) 借用帧的有效数据前缀，不访问总线。
- [`ss::driver::CanTxState::terminal`](../sdk/rust/src/lib.rs) 判断是否已离开发送、撤销或重试状态。终态也可能是超时或失败。
- [`ss::driver::BusFrameReply::bytes`](../sdk/rust/src/lib.rs) 借用已完成长帧中当前分段的有效数据，每段最多 64 字节。
- [`ss::driver::BusFrameReply::is_last`](../sdk/rust/src/lib.rs) 检查当前分段是否已到实际接收末尾。纯发送的空回复也标记为末段。
- [`ss::driver::DriverPacket::bytes`](../sdk/rust/src/lib.rs) 借用本次接收包的有效字节，不读取设备，返回切片长度最多 64 B。
- [`ss::storage::Client::active`](../sdk/rust/src/storage.rs) 查询本地客户端是否仍有请求在途。不读取介质或消息队列。

执行 `python tools/vscode/sdk_docs.py --check` 检查索引是否与源码同步。
