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
