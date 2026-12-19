/* Each leaf has a stable instruction sequence, with no application data. */
.syntax unified
.thumb
.section .ss_abi,"ax",%progbits
.balign 32
.global ss_kernel_time_now
.thumb_func
ss_kernel_time_now:
    mov.w r12, #1
    svc #1
    bx lr
.global ss_kernel_time_sleep
.thumb_func
ss_kernel_time_sleep:
    mov.w r12, #2
    svc #1
    bx lr
.global ss_kernel_thread_yield
.thumb_func
ss_kernel_thread_yield:
    mov.w r12, #3
    svc #1
    bx lr
.global ss_comm_notify_send
.thumb_func
ss_comm_notify_send:
    mov.w r12, #4
    svc #1
    bx lr
.global ss_comm_notify_wait
.thumb_func
ss_comm_notify_wait:
    mov.w r12, #5
    svc #1
    bx lr
.global ss_comm_notify_take_try
.thumb_func
ss_comm_notify_take_try:
    mov.w r12, #6
    svc #1
    bx lr
.global ss_kernel_thread_exit
.thumb_func
ss_kernel_thread_exit:
    mov.w r12, #7
    svc #1
    udf #0
.global ss_kernel_thread_id
.thumb_func
ss_kernel_thread_id:
    mov.w r12, #8
    svc #1
    bx lr

#ifdef SS_SEMAPHORE
.global ss_comm_semaphore_take
.thumb_func
ss_comm_semaphore_take:
    mov.w r12, #16
    svc #1
    bx lr
.global ss_comm_semaphore_give
.thumb_func
ss_comm_semaphore_give:
    mov.w r12, #17
    svc #1
    bx lr
#endif
#ifdef SS_MUTEX
.global ss_comm_mutex_lock
.thumb_func
ss_comm_mutex_lock:
    mov.w r12, #18
    svc #1
    bx lr
.global ss_comm_mutex_unlock
.thumb_func
ss_comm_mutex_unlock:
    mov.w r12, #19
    svc #1
    bx lr
.global ss_comm_mutex_repair
.thumb_func
ss_comm_mutex_repair:
    mov.w r12, #20
    svc #1
    bx lr
#endif
#ifdef SS_QUEUE
.global ss_comm_queue_send
.thumb_func
ss_comm_queue_send:
    mov.w r12, #21
    svc #1
    bx lr
.global ss_comm_queue_receive
.thumb_func
ss_comm_queue_receive:
    mov.w r12, #22
    svc #1
    bx lr
#endif
#ifdef SS_EVENT
.global ss_comm_event_post
.thumb_func
ss_comm_event_post:
    mov.w r12, #23
    svc #1
    bx lr
.global ss_comm_event_wait
.thumb_func
ss_comm_event_wait:
    mov.w r12, #24
    svc #1
    bx lr
.global ss_comm_event_clear
.thumb_func
ss_comm_event_clear:
    mov.w r12, #25
    svc #1
    bx lr
#endif

#ifdef SS_DYNAMIC
.global ss_app_heap_allocate
.thumb_func
ss_app_heap_allocate:
    mov.w r12, #32
    svc #1
    bx lr
.global ss_app_heap_free
.thumb_func
ss_app_heap_free:
    mov.w r12, #33
    svc #1
    bx lr
.global ss_kernel_thread_create
.thumb_func
ss_kernel_thread_create:
    mov.w r12, #34
    svc #1
    bx lr
.global ss_kernel_thread_destroy
.thumb_func
ss_kernel_thread_destroy:
    mov.w r12, #35
    svc #1
    bx lr
.global ss_comm_object_create
.thumb_func
ss_comm_object_create:
    mov.w r12, #36
    svc #1
    bx lr
.global ss_comm_object_destroy
.thumb_func
ss_comm_object_destroy:
    mov.w r12, #37
    svc #1
    bx lr
.global ss_comm_object_apply_try
.thumb_func
ss_comm_object_apply_try:
    mov.w r12, #38
    svc #1
    bx lr
#endif

#ifdef SS_PORTS
.global ss_app_port_write
.thumb_func
ss_app_port_write:
    mov.w r12, #40
    svc #1
    bx lr
.global ss_app_port_read_try
.thumb_func
ss_app_port_read_try:
    mov.w r12, #41
    svc #1
    bx lr
.global ss_app_port_wait
.thumb_func
ss_app_port_wait:
    mov.w r12, #42
    svc #1
    bx lr
.global ss_app_port_reply
.thumb_func
ss_app_port_reply:
    mov.w r12, #43
    svc #1
    bx lr
.global ss_app_port_collect_try
.thumb_func
ss_app_port_collect_try:
    mov.w r12, #44
    svc #1
    bx lr
#endif

#ifdef SS_LIFECYCLE
.global ss_app_start
.thumb_func
ss_app_start:
    mov.w r12, #48
    svc #1
    bx lr
.global ss_app_stop
.thumb_func
ss_app_stop:
    mov.w r12, #49
    svc #1
    bx lr
.global ss_app_pause
.thumb_func
ss_app_pause:
    mov.w r12, #50
    svc #1
    bx lr
.global ss_app_resume
.thumb_func
ss_app_resume:
    mov.w r12, #51
    svc #1
    bx lr
.global ss_app_restart
.thumb_func
ss_app_restart:
    mov.w r12, #52
    svc #1
    bx lr
.global ss_app_status
.thumb_func
ss_app_status:
    mov.w r12, #53
    svc #1
    bx lr
#endif

#ifdef SS_MPU
.global ss_kernel_fault_read
.thumb_func
ss_kernel_fault_read:
    mov.w r12, #60
    svc #1
    bx lr
.global ss_driver_device_check
.thumb_func
ss_driver_device_check:
    mov.w r12, #61
    svc #1
    bx lr
#endif

#ifdef SS_TIME
.global ss_kernel_job_complete
.thumb_func
ss_kernel_job_complete:
    mov.w r12, #64
    svc #1
    bx lr
.global ss_kernel_thread_budget
.thumb_func
ss_kernel_thread_budget:
    mov.w r12, #65
    svc #1
    bx lr
#endif

#ifdef SS_DRIVER
.global ss_driver_gpio_read
.thumb_func
ss_driver_gpio_read:
    mov.w r12, #80
    svc #1
    bx lr
.global ss_driver_gpio_write
.thumb_func
ss_driver_gpio_write:
    mov.w r12, #81
    svc #1
    bx lr
.global ss_driver_uart_send_try
.thumb_func
ss_driver_uart_send_try:
    mov.w r12, #82
    svc #1
    bx lr
.global ss_driver_uart_receive_try
.thumb_func
ss_driver_uart_receive_try:
    mov.w r12, #83
    svc #1
    bx lr
.global ss_driver_spi_transfer
.thumb_func
ss_driver_spi_transfer:
    mov.w r12, #84
    svc #1
    bx lr
.global ss_driver_spi_transfer_word
.thumb_func
ss_driver_spi_transfer_word:
    mov.w r12, #85
    svc #1
    bx lr
.global ss_driver_i2c_read
.thumb_func
ss_driver_i2c_read:
    mov.w r12, #86
    svc #1
    bx lr
.global ss_driver_i2c_write
.thumb_func
ss_driver_i2c_write:
    mov.w r12, #87
    svc #1
    bx lr
.global ss_driver_can_send
.thumb_func
ss_driver_can_send:
    mov.w r12, #88
    svc #1
    bx lr
.global ss_driver_can_receive_try
.thumb_func
ss_driver_can_receive_try:
    mov.w r12, #89
    svc #1
    bx lr
.global ss_driver_pwm_write
.thumb_func
ss_driver_pwm_write:
    mov.w r12, #90
    svc #1
    bx lr
.global ss_driver_adc_read
.thumb_func
ss_driver_adc_read:
    mov.w r12, #91
    svc #1
    bx lr
.global ss_driver_dac_write
.thumb_func
ss_driver_dac_write:
    mov.w r12, #92
    svc #1
    bx lr
.global ss_driver_timer_read
.thumb_func
ss_driver_timer_read:
    mov.w r12, #93
    svc #1
    bx lr
.global ss_driver_flash_read
.thumb_func
ss_driver_flash_read:
    mov.w r12, #94
    svc #1
    bx lr
.global ss_driver_sdio_command
.thumb_func
ss_driver_sdio_command:
    mov.w r12, #95
    svc #1
    bx lr
#endif

#ifdef SS_DMA
.global ss_driver_uart_transmit_async
.thumb_func
ss_driver_uart_transmit_async:
    mov.w r12, #96
    svc #1
    bx lr
.global ss_driver_uart_completion_try
.thumb_func
ss_driver_uart_completion_try:
    mov.w r12, #97
    svc #1
    bx lr
#endif

#ifdef SS_FDCAN
.global ss_driver_fdcan_send_try
.thumb_func
ss_driver_fdcan_send_try:
    mov.w r12, #98
    svc #1
    bx lr
.global ss_driver_fdcan_receive_try
.thumb_func
ss_driver_fdcan_receive_try:
    mov.w r12, #99
    svc #1
    bx lr
#endif

#ifdef SS_SHELL
.global ss_service_shell_query
.thumb_func
ss_service_shell_query:
    mov.w r12, #100
    svc #1
    bx lr
.global ss_service_shell_control
.thumb_func
ss_service_shell_control:
    mov.w r12, #101
    svc #1
    bx lr
#endif

#ifdef SS_LOG
.global ss_service_log_write
.thumb_func
ss_service_log_write:
    mov.w r12, #102
    svc #1
    bx lr
.global ss_service_log_level_set
.thumb_func
ss_service_log_level_set:
    mov.w r12, #103
    svc #1
    bx lr
.global ss_service_log_read
.thumb_func
ss_service_log_read:
    mov.w r12, #104
    svc #1
    bx lr
#endif

#ifdef SS_TRACE
.global ss_service_trace_enable
.thumb_func
ss_service_trace_enable:
    mov.w r12, #105
    svc #1
    bx lr
.global ss_service_trace_read
.thumb_func
ss_service_trace_read:
    mov.w r12, #106
    svc #1
    bx lr
#endif

#ifdef SS_WATCHDOG
.global ss_service_watchdog_feed
.thumb_func
ss_service_watchdog_feed:
    mov.w r12, #107
    svc #1
    bx lr
.global ss_service_watchdog_status
.thumb_func
ss_service_watchdog_status:
    mov.w r12, #108
    svc #1
    bx lr
#endif

#ifdef SS_WORK
.global ss_service_work_submit
.thumb_func
ss_service_work_submit:
    mov.w r12, #110
    svc #1
    bx lr
.global ss_service_work_signal
.thumb_func
ss_service_work_signal:
    mov.w r12, #111
    svc #1
    bx lr
.global ss_service_work_cancel
.thumb_func
ss_service_work_cancel:
    mov.w r12, #112
    svc #1
    bx lr
.global ss_service_work_take_try
.thumb_func
ss_service_work_take_try:
    mov.w r12, #113
    svc #1
    bx lr
#endif

#ifdef SS_PARAMETERS
.global ss_service_parameter_get
.thumb_func
ss_service_parameter_get:
    mov.w r12, #114
    svc #1
    bx lr
.global ss_service_parameter_set
.thumb_func
ss_service_parameter_set:
    mov.w r12, #115
    svc #1
    bx lr
#endif

#ifdef SS_COMMANDS
.global ss_service_command_submit_try
.thumb_func
ss_service_command_submit_try:
    mov.w r12, #116
    svc #1
    bx lr
.global ss_service_command_take_try
.thumb_func
ss_service_command_take_try:
    mov.w r12, #117
    svc #1
    bx lr
.global ss_service_command_reply
.thumb_func
ss_service_command_reply:
    mov.w r12, #118
    svc #1
    bx lr
.global ss_service_command_collect_try
.thumb_func
ss_service_command_collect_try:
    mov.w r12, #119
    svc #1
    bx lr
#endif

#ifdef SS_QSPI
.global ss_driver_qspi_identify
.thumb_func
ss_driver_qspi_identify:
    mov.w r12, #120
    svc #1
    bx lr
#endif

/* Last so simulation never shifts a real call's offset. */
#ifdef SS_SIMULATION
.global ss_arch_simulation_end
.thumb_func
ss_arch_simulation_end:
    mov.w r12, #250
    svc #1
    udf #0
#endif
