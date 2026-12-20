/* Standalone QEMU probe of the actual privileged fill, without the RTOS. */
.syntax unified
.thumb
.section .test_boot,"a",%progbits
.word 0x2001f000, Test_Run

.section .text.Fill_CheckCall,"ax",%progbits
.global Fill_CheckCall
.thumb_func
Fill_CheckCall:
    push {r4-r11,lr}
    sub sp, #12
    str r3, [sp, #4]
    msr primask, r3
    mov r3, sp
    str r3, [sp]
    movs r4, #4
    movs r5, #5
    movs r6, #6
    movs r7, #7
    mov r8, #8
    mov r9, #9
    mov r10, #10
    mov r11, #11
    bl ss_arch_fill_blocks
    movs r0, #1
    mrs r1, primask
    ldr r2, [sp, #4]
    cpsid i
    cmp r1, r2
    bne .Lreturn
    mov r1, sp
    ldr r2, [sp]
    cmp r1, r2
    bne .Lreturn
    .irp n,4,5,6,7,8,9,10,11
    cmp r\n, #\n
    bne .Lreturn
    .endr
    movs r0, #0
.Lreturn:
    add sp, #12
    pop {r4-r11,pc}
