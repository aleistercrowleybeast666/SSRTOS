/* Scalar C ABI to machine ecall. Calls unsupported by the selected build
 * do not appear in the image after section garbage collection. */
.section .text.ss_kernel_time_now,"ax",@progbits
.balign 2
.globl ss_kernel_time_now
.type ss_kernel_time_now,@function
ss_kernel_time_now:
    li a7, 1
    ecall
    ret
.size ss_kernel_time_now, . - ss_kernel_time_now

.section .text.ss_kernel_time_sleep,"ax",@progbits
.balign 2
.globl ss_kernel_time_sleep
.type ss_kernel_time_sleep,@function
ss_kernel_time_sleep:
    li a7, 2
    ecall
    ret
.size ss_kernel_time_sleep, . - ss_kernel_time_sleep

.section .text.ss_kernel_thread_yield,"ax",@progbits
.balign 2
.globl ss_kernel_thread_yield
.type ss_kernel_thread_yield,@function
ss_kernel_thread_yield:
    li a7, 3
    ecall
    ret
.size ss_kernel_thread_yield, . - ss_kernel_thread_yield

.section .text.ss_comm_notify_send,"ax",@progbits
.balign 2
.globl ss_comm_notify_send
.type ss_comm_notify_send,@function
ss_comm_notify_send:
    li a7, 4
    ecall
    ret
.size ss_comm_notify_send, . - ss_comm_notify_send

.section .text.ss_comm_notify_wait,"ax",@progbits
.balign 2
.globl ss_comm_notify_wait
.type ss_comm_notify_wait,@function
ss_comm_notify_wait:
    li a7, 5
    ecall
    ret
.size ss_comm_notify_wait, . - ss_comm_notify_wait

.section .text.ss_comm_notify_take_try,"ax",@progbits
.balign 2
.globl ss_comm_notify_take_try
.type ss_comm_notify_take_try,@function
ss_comm_notify_take_try:
    li a7, 6
    ecall
    ret
.size ss_comm_notify_take_try, . - ss_comm_notify_take_try

.section .text.ss_kernel_thread_exit,"ax",@progbits
.balign 2
.globl ss_kernel_thread_exit
.type ss_kernel_thread_exit,@function
ss_kernel_thread_exit:
    li a7, 7
    ecall
    ret
.size ss_kernel_thread_exit, . - ss_kernel_thread_exit

.section .text.ss_kernel_thread_id,"ax",@progbits
.balign 2
.globl ss_kernel_thread_id
.type ss_kernel_thread_id,@function
ss_kernel_thread_id:
    li a7, 8
    ecall
    ret
.size ss_kernel_thread_id, . - ss_kernel_thread_id

.section .text.ss_app_port_write,"ax",@progbits
.balign 2
.globl ss_app_port_write
.type ss_app_port_write,@function
ss_app_port_write:
    li a7, 40
    ecall
    ret
.size ss_app_port_write, . - ss_app_port_write

.section .text.ss_app_port_read_try,"ax",@progbits
.balign 2
.globl ss_app_port_read_try
.type ss_app_port_read_try,@function
ss_app_port_read_try:
    li a7, 41
    ecall
    ret
.size ss_app_port_read_try, . - ss_app_port_read_try

.section .text.ss_arch_cpu_id,"ax",@progbits
.balign 2
.globl ss_arch_cpu_id
.type ss_arch_cpu_id,@function
ss_arch_cpu_id:
    li a7, 120
    ecall
    ret
.size ss_arch_cpu_id, . - ss_arch_cpu_id

.section .text.ss_arch_ipi_count,"ax",@progbits
.balign 2
.globl ss_arch_ipi_count
.type ss_arch_ipi_count,@function
ss_arch_ipi_count:
    li a7, 121
    ecall
    ret
.size ss_arch_ipi_count, . - ss_arch_ipi_count

.section .text.ss_app_port_wait,"ax",@progbits
.balign 2
.globl ss_app_port_wait
.type ss_app_port_wait,@function
ss_app_port_wait:
    li a7, 42
    ecall
    ret
.size ss_app_port_wait, . - ss_app_port_wait

.section .text.ss_arch_simulation_end,"ax",@progbits
.balign 2
.globl ss_arch_simulation_end
.type ss_arch_simulation_end,@function
ss_arch_simulation_end:
    li a7, 250
    ecall
    unimp
.size ss_arch_simulation_end, . - ss_arch_simulation_end
