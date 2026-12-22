/* Optional leaf for protected, partition-owned PIO media only. */
.syntax unified
.thumb
.section .ss_abi,"ax",%progbits
.balign 2
.global ss_driver_media_try
.type ss_driver_media_try,%function
.thumb_func
ss_driver_media_try:
    mov.w r12, #155
    svc #1
    bx lr
.size ss_driver_media_try, .-ss_driver_media_try
