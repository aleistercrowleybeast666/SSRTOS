/* Each leaf has a stable instruction sequence, with no application data. */
.syntax unified
.thumb
/* Both instruction sets pass the operation in stacked r12. Thumb-1
 * briefly borrows a low register and restores both argument words
 * before SVC, keeping the public AAPCS32 convention and SP alignment. */
.macro ss_call number
#if defined(__ARM_ARCH_6M__) || defined(__ARM_ARCH_8M_BASE__)
    push {r0,r1}
    movs r0, #\number
    mov r12, r0
    pop {r0,r1}
#else
    mov.w r12, #\number
#endif
    svc #1
.endm
.section .ss_abi,"ax",%progbits
.balign 32
.global ss_kernel_time_now
.thumb_func
ss_kernel_time_now:
    ss_call 1
    bx lr
.global ss_kernel_time_sleep
.thumb_func
ss_kernel_time_sleep:
    ss_call 2
    bx lr
.global ss_kernel_thread_yield
.thumb_func
ss_kernel_thread_yield:
    ss_call 3
    bx lr
.global ss_comm_notify_send
.thumb_func
ss_comm_notify_send:
    ss_call 4
    bx lr
.global ss_comm_notify_wait
.thumb_func
ss_comm_notify_wait:
    ss_call 5
    bx lr
.global ss_comm_notify_take_try
.thumb_func
ss_comm_notify_take_try:
    ss_call 6
    bx lr
.global ss_kernel_thread_exit
.thumb_func
ss_kernel_thread_exit:
    ss_call 7
    udf #0
.global ss_kernel_thread_id
.thumb_func
ss_kernel_thread_id:
    ss_call 8
    bx lr

#ifdef SS_SEMAPHORE
.global ss_comm_semaphore_take
.thumb_func
ss_comm_semaphore_take:
    ss_call 16
    bx lr
.global ss_comm_semaphore_give
.thumb_func
ss_comm_semaphore_give:
    ss_call 17
    bx lr
#endif
#ifdef SS_MUTEX
.global ss_comm_mutex_lock
.thumb_func
ss_comm_mutex_lock:
    ss_call 18
    bx lr
.global ss_comm_mutex_unlock
.thumb_func
ss_comm_mutex_unlock:
    ss_call 19
    bx lr
.global ss_comm_mutex_repair
.thumb_func
ss_comm_mutex_repair:
    ss_call 20
    bx lr
#endif
#ifdef SS_QUEUE
.global ss_comm_queue_send
.thumb_func
ss_comm_queue_send:
    ss_call 21
    bx lr
.global ss_comm_queue_receive
.thumb_func
ss_comm_queue_receive:
    ss_call 22
    bx lr
#endif
#ifdef SS_EVENT
.global ss_comm_event_post
.thumb_func
ss_comm_event_post:
    ss_call 23
    bx lr
.global ss_comm_event_wait
.thumb_func
ss_comm_event_wait:
    ss_call 24
    bx lr
.global ss_comm_event_clear
.thumb_func
ss_comm_event_clear:
    ss_call 25
    bx lr
#endif

#ifdef SS_STREAM
.global ss_comm_stream_write_try
.thumb_func
ss_comm_stream_write_try:
    ss_call 26
    bx lr
.global ss_comm_stream_read_try
.thumb_func
ss_comm_stream_read_try:
    ss_call 27
    bx lr
#endif
#ifdef SS_MESSAGE
.global ss_comm_message_send_try
.thumb_func
ss_comm_message_send_try:
    ss_call 28
    bx lr
.global ss_comm_message_receive_try
.thumb_func
ss_comm_message_receive_try:
    ss_call 29
    bx lr
#endif
#ifdef SS_WAITSET
.global ss_comm_waitset_wait
.thumb_func
ss_comm_waitset_wait:
    ss_call 30
    bx lr
#endif

#ifdef SS_DYNAMIC
.global ss_app_heap_allocate
.thumb_func
ss_app_heap_allocate:
    ss_call 32
    bx lr
.global ss_app_heap_free
.thumb_func
ss_app_heap_free:
    ss_call 33
    bx lr
.global ss_kernel_thread_create
.thumb_func
ss_kernel_thread_create:
    ss_call 34
    bx lr
.global ss_kernel_thread_destroy
.thumb_func
ss_kernel_thread_destroy:
    ss_call 35
    bx lr
.global ss_comm_object_create
.thumb_func
ss_comm_object_create:
    ss_call 36
    bx lr
.global ss_comm_object_destroy
.thumb_func
ss_comm_object_destroy:
    ss_call 37
    bx lr
.global ss_comm_object_apply_try
.thumb_func
ss_comm_object_apply_try:
    ss_call 38
    bx lr
#endif

#ifdef SS_PORTS
.global ss_app_port_write
.thumb_func
ss_app_port_write:
    ss_call 40
    bx lr
.global ss_app_port_read_try
.thumb_func
ss_app_port_read_try:
    ss_call 41
    bx lr
.global ss_app_port_wait
.thumb_func
ss_app_port_wait:
    ss_call 42
    bx lr
.global ss_app_port_reply
.thumb_func
ss_app_port_reply:
    ss_call 43
    bx lr
.global ss_app_port_collect_try
.thumb_func
ss_app_port_collect_try:
    ss_call 44
    bx lr
#endif

#ifdef SS_LIFECYCLE
.global ss_app_start
.thumb_func
ss_app_start:
    ss_call 48
    bx lr
.global ss_app_stop
.thumb_func
ss_app_stop:
    ss_call 49
    bx lr
.global ss_app_pause
.thumb_func
ss_app_pause:
    ss_call 50
    bx lr
.global ss_app_resume
.thumb_func
ss_app_resume:
    ss_call 51
    bx lr
.global ss_app_restart
.thumb_func
ss_app_restart:
    ss_call 52
    bx lr
.global ss_app_status
.thumb_func
ss_app_status:
    ss_call 53
    bx lr
#endif

#ifdef SS_MPU
.global ss_kernel_fault_read
.thumb_func
ss_kernel_fault_read:
    ss_call 60
    bx lr
.global ss_driver_device_check
.thumb_func
ss_driver_device_check:
    ss_call 61
    bx lr
#endif

#ifdef SS_TIME
.global ss_kernel_job_complete
.thumb_func
ss_kernel_job_complete:
    ss_call 64
    bx lr
.global ss_kernel_thread_budget
.thumb_func
ss_kernel_thread_budget:
    ss_call 65
    bx lr
.global ss_kernel_thread_meter
.thumb_func
ss_kernel_thread_meter:
    ss_call 66
    bx lr
#endif

#ifdef SS_POOL
.global ss_comm_pool_acquire_try
.thumb_func
ss_comm_pool_acquire_try:
    ss_call 70
    bx lr
.global ss_comm_pool_view
.thumb_func
ss_comm_pool_view:
    ss_call 71
    bx lr
.global ss_comm_pool_send_try
.thumb_func
ss_comm_pool_send_try:
    ss_call 72
    bx lr
.global ss_comm_pool_receive_try
.thumb_func
ss_comm_pool_receive_try:
    ss_call 73
    bx lr
.global ss_comm_pool_release
.thumb_func
ss_comm_pool_release:
    ss_call 74
    bx lr
#endif

#ifdef SS_DRIVER
.global ss_driver_gpio_read
.thumb_func
ss_driver_gpio_read:
    ss_call 80
    bx lr
.global ss_driver_gpio_write
.thumb_func
ss_driver_gpio_write:
    ss_call 81
    bx lr
.global ss_driver_uart_send_try
.thumb_func
ss_driver_uart_send_try:
    ss_call 82
    bx lr
.global ss_driver_uart_receive_try
.thumb_func
ss_driver_uart_receive_try:
    ss_call 83
    bx lr
.global ss_driver_spi_transfer
.thumb_func
ss_driver_spi_transfer:
    ss_call 84
    bx lr
.global ss_driver_spi_transfer_word
.thumb_func
ss_driver_spi_transfer_word:
    ss_call 85
    bx lr
.global ss_driver_i2c_read
.thumb_func
ss_driver_i2c_read:
    ss_call 86
    bx lr
.global ss_driver_i2c_write
.thumb_func
ss_driver_i2c_write:
    ss_call 87
    bx lr
.global ss_driver_can_send
.thumb_func
ss_driver_can_send:
    ss_call 88
    bx lr
.global ss_driver_can_receive_try
.thumb_func
ss_driver_can_receive_try:
    ss_call 89
    bx lr
.global ss_driver_pwm_write
.thumb_func
ss_driver_pwm_write:
    ss_call 90
    bx lr
.global ss_driver_adc_read
.thumb_func
ss_driver_adc_read:
    ss_call 91
    bx lr
.global ss_driver_dac_write
.thumb_func
ss_driver_dac_write:
    ss_call 92
    bx lr
.global ss_driver_timer_read
.thumb_func
ss_driver_timer_read:
    ss_call 93
    bx lr
.global ss_driver_flash_read
.thumb_func
ss_driver_flash_read:
    ss_call 94
    bx lr
.global ss_driver_sdio_command
.thumb_func
ss_driver_sdio_command:
    ss_call 95
    bx lr
#endif

#ifdef SS_DMA
.global ss_driver_uart_transmit_async
.thumb_func
ss_driver_uart_transmit_async:
    ss_call 96
    bx lr
.global ss_driver_uart_completion_try
.thumb_func
ss_driver_uart_completion_try:
    ss_call 97
    bx lr
#endif

#ifdef SS_FDCAN
.global ss_driver_fdcan_send_try
.thumb_func
ss_driver_fdcan_send_try:
    ss_call 98
    bx lr
.global ss_driver_fdcan_receive_try
.thumb_func
ss_driver_fdcan_receive_try:
    ss_call 99
    bx lr
#endif

#ifdef SS_BUS
.global ss_driver_spi_start
.thumb_func
ss_driver_spi_start:
    ss_call 150
    bx lr
.global ss_driver_i2c_start
.thumb_func
ss_driver_i2c_start:
    ss_call 151
    bx lr
.global ss_driver_bus_poll_try
.thumb_func
ss_driver_bus_poll_try:
    ss_call 152
    bx lr
.global ss_driver_bus_cancel
.thumb_func
ss_driver_bus_cancel:
    ss_call 153
    bx lr
#endif

#ifdef SS_UART_RX
.global ss_driver_uart_read_try
.thumb_func
ss_driver_uart_read_try:
    ss_call 154
    bx lr
#endif

#ifdef SS_SHELL
.global ss_service_shell_query
.thumb_func
ss_service_shell_query:
    ss_call 100
    bx lr
.global ss_service_shell_control
.thumb_func
ss_service_shell_control:
    ss_call 101
    bx lr
#endif

#ifdef SS_LOG
.global ss_service_log_write
.thumb_func
ss_service_log_write:
    ss_call 102
    bx lr
.global ss_service_log_level_set
.thumb_func
ss_service_log_level_set:
    ss_call 103
    bx lr
.global ss_service_log_read
.thumb_func
ss_service_log_read:
    ss_call 104
    bx lr
#endif

#ifdef SS_TRACE
.global ss_service_trace_enable
.thumb_func
ss_service_trace_enable:
    ss_call 105
    bx lr
.global ss_service_trace_read
.thumb_func
ss_service_trace_read:
    ss_call 106
    bx lr
#endif

#ifdef SS_WATCHDOG
.global ss_service_watchdog_feed
.thumb_func
ss_service_watchdog_feed:
    ss_call 107
    bx lr
.global ss_service_watchdog_status
.thumb_func
ss_service_watchdog_status:
    ss_call 108
    bx lr
#endif

#ifdef SS_WORK
.global ss_service_work_submit
.thumb_func
ss_service_work_submit:
    ss_call 110
    bx lr
.global ss_service_work_signal
.thumb_func
ss_service_work_signal:
    ss_call 111
    bx lr
.global ss_service_work_cancel
.thumb_func
ss_service_work_cancel:
    ss_call 112
    bx lr
.global ss_service_work_take_try
.thumb_func
ss_service_work_take_try:
    ss_call 113
    bx lr
#endif

#ifdef SS_PARAMETERS
.global ss_service_parameter_get
.thumb_func
ss_service_parameter_get:
    ss_call 114
    bx lr
.global ss_service_parameter_set
.thumb_func
ss_service_parameter_set:
    ss_call 115
    bx lr
#endif

#ifdef SS_COMMANDS
.global ss_service_command_submit_try
.thumb_func
ss_service_command_submit_try:
    ss_call 116
    bx lr
.global ss_service_command_take_try
.thumb_func
ss_service_command_take_try:
    ss_call 117
    bx lr
.global ss_service_command_reply
.thumb_func
ss_service_command_reply:
    ss_call 118
    bx lr
.global ss_service_command_collect_try
.thumb_func
ss_service_command_collect_try:
    ss_call 119
    bx lr
#endif

#ifdef SS_QSPI
.global ss_driver_qspi_identify
.thumb_func
ss_driver_qspi_identify:
    ss_call 120
    bx lr
#endif

#ifdef SS_DEBUG_SNAPSHOT
.global ss_service_debug_publish
.thumb_func
ss_service_debug_publish:
    ss_call 121
    bx lr
#endif


#ifdef SS_TIMER_CONTROL
.global ss_driver_timer_configure
.thumb_func
ss_driver_timer_configure:
    ss_call 122
    bx lr
.global ss_driver_timer_run
.thumb_func
ss_driver_timer_run:
    ss_call 123
    bx lr
.global ss_driver_timer_reset
.thumb_func
ss_driver_timer_reset:
    ss_call 124
    bx lr
.global ss_driver_timer_query
.thumb_func
ss_driver_timer_query:
    ss_call 125
    bx lr
#endif

#ifdef SS_SD_READ
.global ss_driver_sd_read_try
.thumb_func
ss_driver_sd_read_try:
    ss_call 126
    bx lr
#endif

#ifdef SS_RECORDS
.global ss_app_port_write_bytes
.thumb_func
ss_app_port_write_bytes:
    ss_call 140
    bx lr
.global ss_app_port_read_bytes_try
.thumb_func
ss_app_port_read_bytes_try:
    ss_call 141
    bx lr
#endif

#ifdef SS_CAN_TX
.global ss_driver_can_submit_try
.thumb_func
ss_driver_can_submit_try:
    ss_call 156
    bx lr
.global ss_driver_can_status
.thumb_func
ss_driver_can_status:
    ss_call 157
    bx lr
.global ss_driver_can_cancel
.thumb_func
ss_driver_can_cancel:
    ss_call 158
    bx lr
.global ss_driver_can_read_try
.thumb_func
ss_driver_can_read_try:
    ss_call 159
    bx lr
.global ss_driver_can_diagnostics
.thumb_func
ss_driver_can_diagnostics:
    ss_call 160
    bx lr
.global ss_driver_can_recover
.thumb_func
ss_driver_can_recover:
    ss_call 161
    bx lr
#endif

#ifdef SS_EXTI
.global ss_driver_gpio_edge_try
.thumb_func
ss_driver_gpio_edge_try:
    ss_call 162
    bx lr
#endif

#ifdef SS_CAPTURE
.global ss_driver_timer_capture_try
.thumb_func
ss_driver_timer_capture_try:
    ss_call 163
    bx lr
#endif

#ifdef SS_UART_BURST
.global ss_driver_uart_dma_start
.thumb_func
ss_driver_uart_dma_start:
    ss_call 164
    bx lr
#endif

#ifdef SS_ADC_SCAN
.global ss_driver_adc_scan_start
.thumb_func
ss_driver_adc_scan_start:
    ss_call 165
    bx lr
#endif

#ifdef SS_BUS_RECOVER
.global ss_driver_i2c_recover_start
.thumb_func
ss_driver_i2c_recover_start:
    ss_call 166
    bx lr
#endif

#ifdef SS_HW_WATCHDOG
.global ss_driver_watchdog_status
.thumb_func
ss_driver_watchdog_status:
    ss_call 167
    bx lr
.global ss_driver_watchdog_refresh_try
.thumb_func
ss_driver_watchdog_refresh_try:
    ss_call 168
    bx lr
#endif

#ifdef SS_RTC
.global ss_driver_rtc_read_try
.thumb_func
ss_driver_rtc_read_try:
    ss_call 169
    bx lr
.global ss_driver_rtc_set_start
.thumb_func
ss_driver_rtc_set_start:
    ss_call 170
    bx lr
.global ss_driver_rtc_set_status
.thumb_func
ss_driver_rtc_set_status:
    ss_call 171
    bx lr
#endif

#ifdef SS_DAC_PAIR
.global ss_driver_dac_write_pair
.thumb_func
ss_driver_dac_write_pair:
    ss_call 172
    bx lr
#endif

#ifdef SS_LIN
.global ss_driver_uart_lin_send_break_try
.thumb_func
ss_driver_uart_lin_send_break_try:
    ss_call 173
    bx lr
.global ss_driver_uart_lin_take_break_try
.thumb_func
ss_driver_uart_lin_take_break_try:
    ss_call 174
    bx lr
#endif

#ifdef SS_LINE
.global ss_driver_uart_tx_complete_try
.thumb_func
ss_driver_uart_tx_complete_try:
    ss_call 175
    bx lr
#endif

#ifdef SS_USB
.global ss_driver_usb_control
.thumb_func
ss_driver_usb_control:
    ss_call 176
    bx lr
.global ss_driver_usb_write_try
.thumb_func
ss_driver_usb_write_try:
    ss_call 177
    bx lr
.global ss_driver_usb_read_try
.thumb_func
ss_driver_usb_read_try:
    ss_call 178
    bx lr
#endif

#ifdef SS_FMC
.global ss_driver_sdram_window
.thumb_func
ss_driver_sdram_window:
    ss_call 179
    bx lr
#endif

#ifdef SS_IFLASH
.global ss_driver_flash_layout
.thumb_func
ss_driver_flash_layout:
    ss_call 180
    bx lr
.global ss_driver_flash_data_read
.thumb_func
ss_driver_flash_data_read:
    ss_call 181
    bx lr
.global ss_driver_flash_erase_start
.thumb_func
ss_driver_flash_erase_start:
    ss_call 182
    bx lr
.global ss_driver_flash_program_start
.thumb_func
ss_driver_flash_program_start:
    ss_call 183
    bx lr
.global ss_driver_flash_complete_try
.thumb_func
ss_driver_flash_complete_try:
    ss_call 184
    bx lr
#endif

#ifdef SS_LPTIM
.global ss_driver_lptim_start
.thumb_func
ss_driver_lptim_start:
    ss_call 185
    bx lr
.global ss_driver_lptim_sample
.thumb_func
ss_driver_lptim_sample:
    ss_call 186
    bx lr
.global ss_driver_lptim_take
.thumb_func
ss_driver_lptim_take:
    ss_call 187
    bx lr
.global ss_driver_lptim_cancel
.thumb_func
ss_driver_lptim_cancel:
    ss_call 188
    bx lr
#endif

#ifdef SS_UART_EVENTS
.global ss_driver_uart_irq_start
.thumb_func
ss_driver_uart_irq_start:
    ss_call 189
    bx lr
#endif

#ifdef SS_DMA2D
.global ss_driver_dma2d_start
.thumb_func
ss_driver_dma2d_start:
    ss_call 190
    bx lr
#endif

#ifdef SS_FRAME
.global ss_driver_bus_frame_start
.thumb_func
ss_driver_bus_frame_start:
    ss_call 191
    bx lr
.global ss_driver_bus_frame_write
.thumb_func
ss_driver_bus_frame_write:
    ss_call 192
    bx lr
.global ss_driver_bus_frame_read_try
.thumb_func
ss_driver_bus_frame_read_try:
    ss_call 193
    bx lr
#endif

/* Last so simulation never shifts a real call's offset. */
#ifdef SS_SIMULATION
.global ss_arch_simulation_end
.thumb_func
ss_arch_simulation_end:
    ss_call 250
    udf #0
#endif
