"""Reviewed ARM syscall numbers; order also fixes per-image veneer positions."""
import re

from . import require


# Feature, first R12 value, public names without the ss_ prefix.
GROUPS = [
    (None, 1, "kernel_time_now kernel_time_sleep kernel_thread_yield comm_notify_send "
              "comm_notify_wait comm_notify_take_try kernel_thread_exit kernel_thread_id"),
    ("SS_SEMAPHORE", 16, "comm_semaphore_take comm_semaphore_give"),
    ("SS_MUTEX", 18, "comm_mutex_lock comm_mutex_unlock comm_mutex_repair"),
    ("SS_QUEUE", 21, "comm_queue_send comm_queue_receive"),
    ("SS_EVENT", 23, "comm_event_post comm_event_wait comm_event_clear"),
    ("SS_STREAM", 26, "comm_stream_write_try comm_stream_read_try"),
    ("SS_MESSAGE", 28, "comm_message_send_try comm_message_receive_try"),
    ("SS_WAITSET", 30, "comm_waitset_wait"),
    ("SS_DYNAMIC", 32, "app_heap_allocate app_heap_free kernel_thread_create kernel_thread_destroy "
                       "comm_object_create comm_object_destroy comm_object_apply_try"),
    ("SS_PORTS", 40, "app_port_write app_port_read_try app_port_wait app_port_reply app_port_collect_try"),
    ("SS_LIFECYCLE", 48, "app_start app_stop app_pause app_resume app_restart app_status"),
    ("SS_MPU", 60, "kernel_fault_read driver_device_check"),
    ("SS_TIME", 64, "kernel_job_complete kernel_thread_budget kernel_thread_meter"),
    ("SS_POOL", 70, "comm_pool_acquire_try comm_pool_view comm_pool_send_try comm_pool_receive_try comm_pool_release"),
    ("SS_DRIVER", 80, "driver_gpio_read driver_gpio_write driver_uart_send_try driver_uart_receive_try "
                      "driver_spi_transfer driver_spi_transfer_word driver_i2c_read driver_i2c_write "
                      "driver_can_send driver_can_receive_try driver_pwm_write driver_adc_read "
                      "driver_dac_write driver_timer_read driver_flash_read driver_sdio_command"),
    ("SS_DMA", 96, "driver_uart_transmit_async driver_uart_completion_try"),
    ("SS_FDCAN", 98, "driver_fdcan_send_try driver_fdcan_receive_try"),
    ("SS_BUS", 150, "driver_spi_start driver_i2c_start driver_bus_poll_try driver_bus_cancel"),
    ("SS_UART_RX", 154, "driver_uart_read_try"),
    ("SS_SHELL", 100, "service_shell_query service_shell_control"),
    ("SS_LOG", 102, "service_log_write service_log_level_set service_log_read"),
    ("SS_TRACE", 105, "service_trace_enable service_trace_read"),
    ("SS_WATCHDOG", 107, "service_watchdog_feed service_watchdog_status"),
    ("SS_WORK", 110, "service_work_submit service_work_signal service_work_cancel service_work_take_try"),
    ("SS_PARAMETERS", 114, "service_parameter_get service_parameter_set"),
    ("SS_COMMANDS", 116, "service_command_submit_try service_command_take_try "
                         "service_command_reply service_command_collect_try"),
    ("SS_QSPI", 120, "driver_qspi_identify"),
    ("SS_DEBUG_SNAPSHOT", 121, "service_debug_publish"),
    ("SS_TIMER_CONTROL", 122, "driver_timer_configure driver_timer_run driver_timer_reset driver_timer_query"),
    ("SS_SD_READ", 126, "driver_sd_read_try"),
    ("SS_RECORDS", 140, "app_port_write_bytes app_port_read_bytes_try"),
    ("SS_CAN_TX", 156, "driver_can_submit_try driver_can_status driver_can_cancel driver_can_read_try driver_can_diagnostics driver_can_recover"),
    ("SS_EXTI", 162, "driver_gpio_edge_try"),
    ("SS_CAPTURE", 163, "driver_timer_capture_try"),
    ("SS_UART_BURST", 164, "driver_uart_dma_start"),
    ("SS_ADC_SCAN", 165, "driver_adc_scan_start"),
    ("SS_BUS_RECOVER", 166, "driver_i2c_recover_start"),
    ("SS_HW_WATCHDOG", 167, "driver_watchdog_status driver_watchdog_refresh_try"),
    ("SS_RTC", 169, "driver_rtc_read_try driver_rtc_set_start driver_rtc_set_status"),
    ("SS_DAC_PAIR", 172, "driver_dac_write_pair"),
    ("SS_LIN", 173, "driver_uart_lin_send_break_try driver_uart_lin_take_break_try"),
    ("SS_LINE", 175, "driver_uart_tx_complete_try"),
    ("SS_USB", 176, "driver_usb_control driver_usb_write_try driver_usb_read_try"),
    ("SS_FMC", 179, "driver_sdram_window"),
    ("SS_IFLASH", 180, "driver_flash_layout driver_flash_data_read driver_flash_erase_start driver_flash_program_start driver_flash_complete_try"),
    ("SS_LPTIM", 185, "driver_lptim_start driver_lptim_sample driver_lptim_take driver_lptim_cancel"),
    ("SS_UART_EVENTS", 189, "driver_uart_irq_start"),
    ("SS_DMA2D", 190, "driver_dma2d_start"),
    ("SS_FRAME", 191, "driver_bus_frame_start driver_bus_frame_write driver_bus_frame_read_try"),
    ("SS_SIMULATION", 250, "arch_simulation_end"),
]
FEATURES = {gate for gate, _, _ in GROUPS if gate}


def calls(features):
    return [(number, "ss_" + name) for gate, first, names in GROUPS if not gate or gate in features
            for number, name in enumerate(names.split(), first)]


def without_comments(path):
    return re.sub(r"(?s)/\*.*?\*/|//[^\n]*", "", path.read_text(encoding="utf-8"))


def check(root):
    documented = calls(FEATURES) + [(155, "ss_driver_media_try")]
    extra = without_comments(root / "arch/arm/media.S")
    require(" ".join(extra.split()) == (
        '.syntax unified .thumb .section .ss_abi,"ax",%progbits .balign 2 .global ss_driver_media_try '
        '.type ss_driver_media_try,%function .thumb_func ss_driver_media_try: mov.w r12, #155 '
        'svc #1 bx lr .size ss_driver_media_try, .-ss_driver_media_try'), "optional media veneer")
    for keys in zip(*documented):
        require(len(set(keys)) == len(keys), "duplicate syscall name or number")
    text = without_comments(root / "arch/arm/syscalls.S")
    lines = [" ".join(s.split()) for s in text.splitlines() if s.strip()]
    require(lines.count(".balign 32") == 1, "unexpected syscall alignment")
    expected = []
    for gate, first, names in GROUPS:
        if gate:
            expected.append("#ifdef " + gate)
        for op, short in enumerate(names.split(), first):
            name = "ss_" + short
            expected.extend([f".global {name}", ".thumb_func", name + ":", f"ss_call {op}",
                             "udf #0" if op in (7, 250) else "bx lr"])
        if gate:
            expected.append("#endif")
    actual = lines[lines.index(".balign 32") + 1:]
    for i, (want, got) in enumerate(zip(expected, actual)):
        require(want == got, f"SVC item {i}: expected '{want}', found '{got}'")
    require(len(actual) == len(expected), "unexpected syscall table length")
    headers = "\n".join(without_comments(p) for p in (root / "sdk/c/include").rglob("*.h"))
    prototypes = set(re.findall(r"(?m)^\w[\w\s()]*?\b(ss_\w+)\s*\([^;{}]*\)\s*;", headers))
    missing = [name for number, name in documented if name not in prototypes]
    require(not missing, f"missing C declarations: {missing}")
    return {"calls": len(documented), "features": len(FEATURES)}
