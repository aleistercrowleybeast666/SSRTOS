/* Thumb-1 single-core entry. MSP is reserved for handlers. PSP stores the
 * same 9 software words as the integer ARMv7-M adapter. No VTOR, CFSR,
 * BASEPRI, FPU, relocation or configurable fault handler is assumed.
 * SS_MPU selects only reviewed M0+ targets with PMSAv6 and nPRIV. */
.syntax unified
.thumb

.section .vectors,"a",%progbits
#if SS_IRQ_COUNT > 112
.balign 1024
#else
.balign 256
#endif
.global ss_arch_vectors
ss_arch_vectors:
    .word __msp_top, Reset_Handler, NMI_Handler, HardFault_Handler
    .word 0, 0, 0, 0, 0, 0, 0
    .word SVC_Handler, 0, 0, PendSV_Handler, SysTick_Handler
#ifdef SS_CYCLE_BUDGET
    .rept SS_BUDGET_IRQ
    .word ss_arch_irq
    .endr
    .word ss_budget_irq
    .rept (SS_IRQ_COUNT - SS_BUDGET_IRQ - 1)
#else
    .rept SS_IRQ_COUNT
#endif
    .word ss_arch_irq
    .endr

.section .text.Reset_Handler,"ax",%progbits
.global Reset_Handler
.thumb_func
Reset_Handler:
    cpsid i
#ifdef SS_COMPACT_STACK
    /* Same sentinel as entry.S. No stack access before the first call. */
    ldr r0, =__msp_floor
    ldr r1, =__msp_top
    ldr r2, =0xa55a3cc3
.Lpaint_msp:
    str r2, [r0]
    adds r0, #4
    cmp r0, r1
    blo .Lpaint_msp
#endif
#ifdef __ARM_ARCH_8M_BASE__
    ldr r0, =__msp_floor
    msr msplim, r0
    isb
#endif
    ldr r0, =__data_load
    ldr r1, =__data_start
    ldr r2, =__data_end
1:  cmp r1, r2
    bhs 2f
    ldmia r0!, {r3}
    stmia r1!, {r3}
    b 1b
2:  ldr r1, =__bss_start
    ldr r2, =__bss_end
    movs r3, #0
3:  cmp r1, r2
    bhs 4f
    stmia r1!, {r3}
    b 3b
4:  bl ss_arch_init
    cpsie i
    svc #0
    udf #0
    .ltorg

.section .text.exceptions,"ax",%progbits
.global SVC_Handler
.thumb_func
SVC_Handler:
    cpsid i
    mov r1, lr
    movs r2, #4
    tst r1, r2
    bne 1f
    bl ss_arch_first
    ldr r2, =__msp_top
    msr msp, r2
    b restore
1:  mrs r0, psp
    push {r2,lr}
    bl ss_arch_svc
    pop {r2,r3}
    cmp r0, #0
    bne restore
    cpsie i
    bx r3

.global SysTick_Handler
.thumb_func
SysTick_Handler:
    cpsid i
    push {r2,lr}
    bl ss_arch_tick
    pop {r2,r3}
    cpsie i
    bx r3

.global PendSV_Handler
.thumb_func
PendSV_Handler:
    cpsid i
    mrs r0, psp
    mov r1, lr
    push {r0,lr}
    bl ss_arch_check_stack
    cmp r0, #0
    pop {r0,r1}
    beq bad_stack
    /* Save the low registers before borrowing them for the high half. */
    subs r0, #36
    stmia r0!, {r4-r7}
    mov r4, r8
    mov r5, r9
    mov r6, r10
    mov r7, r11
    stmia r0!, {r4-r7}
    str r1, [r0]
    subs r0, #32
    bl ss_arch_switch
restore:
#ifdef SS_MPU
    /* r0:r1 is the AAPCS32 Restore pair. Never load EXC_RETURN from
     * the PSP software frame, which belongs to the unprivileged app. */
    mov r2, r1
#endif
    mov r1, r0
    adds r1, #16
    ldmia r1!, {r4-r7}
    mov r8, r4
    mov r9, r5
    mov r10, r6
    mov r11, r7
#ifndef SS_MPU
    ldr r2, [r1]
#endif
    adds r1, #4
    ldmia r0!, {r4-r7}
    msr psp, r1
    isb
    cpsie i
    bx r2

bad_stack:
    movs r2, #0
    b fault_entry

.global NMI_Handler, HardFault_Handler
.thumb_func
NMI_Handler:
.thumb_func
HardFault_Handler:
    cpsid i
    mov r1, lr
    movs r2, #4
    tst r1, r2
    bne 1f
    mrs r0, msp
    b 2f
1:  mrs r0, psp
2:  mrs r2, ipsr
fault_entry:
    bl ss_arch_fault
#ifdef SS_MPU
    b restore
#else
    udf #0
#endif

#ifdef SS_CYCLE_BUDGET
.global ss_budget_irq
.thumb_func
ss_budget_irq:
    cpsid i
    push {r2,lr}
    bl ss_arch_budget
    pop {r2,r3}
    cpsie i
    bx r3
#endif

.global ss_arch_irq
.thumb_func
ss_arch_irq:
    cpsid i
    mrs r0, ipsr
    subs r0, #16
    push {r2,lr}
    bl ss_platform_irq
    pop {r2,r3}
    cpsie i
    bx r3
    .ltorg

#ifdef SS_MPU
/* r0: aligned SRAM destination, r1: count of complete 32-byte blocks,
 * r2: repeated word. Called only from serialized kernel initialization.
 * Two store-multiples cover one block. Preserve r4/r5 and 8-byte MSP
 * alignment, leave the interrupt mask and the destination bounds alone. */
.section .text.ss_arch_fill_blocks,"ax",%progbits
.global ss_arch_fill_blocks
.type ss_arch_fill_blocks, %function
.thumb_func
ss_arch_fill_blocks:
    cmp r1, #0
    beq .Lfill_return
    push {r4,r5}
    mov r3, r2
    mov r4, r2
    mov r5, r2
.Lfill_block:
    stmia r0!, {r2-r5}
    stmia r0!, {r2-r5}
    subs r1, #1
    bne .Lfill_block
    pop {r4,r5}
.Lfill_return:
    bx lr
.size ss_arch_fill_blocks, . - ss_arch_fill_blocks
#endif

.section .text.idle,"ax",%progbits
.global ss_arch_idle
.thumb_func
ss_arch_idle:
    wfi
    b ss_arch_idle
