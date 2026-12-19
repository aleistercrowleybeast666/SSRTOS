/* Windowed ABI. a2..a4 are the arguments and a2 holds the result. */
.macro veneer name, number
    .section .text.\name,"ax",@progbits
    .align 4
    .global \name
    .type \name,@function
\name:
    entry a1, 32
    movi a7, \number
    syscall
    .if \number == 250
    ill
    .else
    retw
    .endif
    .size \name, . - \name
.endm
veneer ss_kernel_time_now, 1
veneer ss_kernel_time_sleep, 2
veneer ss_kernel_thread_yield, 3
veneer ss_comm_notify_send, 4
veneer ss_comm_notify_wait, 5
veneer ss_comm_notify_take_try, 6
veneer ss_kernel_thread_exit, 7
veneer ss_kernel_thread_id, 8
veneer ss_app_port_write, 40
veneer ss_app_port_read_try, 41
veneer ss_app_port_wait, 42
veneer ss_arch_cpu_id, 120
veneer ss_arch_ipi_count, 121
#if SS_SIMULATION
veneer ss_arch_simulation_end, 250
#endif
.section .note.GNU-stack,"",@progbits
