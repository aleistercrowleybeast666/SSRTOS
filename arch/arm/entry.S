/* ARMv7-M, ARMv7E-M and single-domain ARMv8-M Mainline, unified syntax. MSP belongs to exceptions only.
 * Software frame (low to high): r4..r11, EXC_RETURN, optional s16..s31.
 * EXC_RETURN in the PSP frame is diagnostic only with an MPU. The kernel
 * returns the protected value in r1. Lazy FP stacking is disabled. */
.syntax unified
.thumb

.section .vectors,"a",%progbits
#if SS_IRQ_COUNT > 112
.balign 1024
#else
.balign 512
#endif
.global ss_arch_vectors
ss_arch_vectors:
    .word __msp_top, Reset_Handler
    .word NMI_Handler, HardFault_Handler, MemManage_Handler
    .word BusFault_Handler, UsageFault_Handler
#ifdef __ARM_ARCH_8M_MAIN__
    .word SecureFault_Handler, 0, 0, 0
#else
    .word 0, 0, 0, 0
#endif
    .word SVC_Handler, DebugMon_Handler, 0, PendSV_Handler, SysTick_Handler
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
    /* Before the first call, MSP is at the top and the stack is unused.
     * A debug read after a workload can measure the disturbed suffix. */
    ldr r0, =__msp_floor
    ldr r1, =__msp_top
    ldr r2, =0xa55a3cc3
.Lpaint_msp:
    str r2, [r0], #4
    cmp r0, r1
    blo .Lpaint_msp
#endif
#ifdef __ARM_ARCH_8M_MAIN__
    ldr r0, =__msp_floor
    msr msplim, r0
    isb
#endif
    ldr r0, =__data_load
    ldr r1, =__data_start
    ldr r2, =__data_end
1:  cmp r1, r2
    bhs 2f
    ldr r3, [r0], #4
    str r3, [r1], #4
    b 1b
2:  ldr r1, =__bss_start
    ldr r2, =__bss_end
    movs r3, #0
3:  cmp r1, r2
    bhs 4f
    str r3, [r1], #4
    b 3b
4:
#ifdef __ARM_FP
    ldr r0, =0xe000ed88
    ldr r1, [r0]
    orr r1, r1, #0x00f00000
    str r1, [r0]
    dsb
    isb
    ldr r0, =0xe000ef34
    ldr r1, [r0]
    orr r1, r1, #0x80000000
    bic r1, r1, #0x40000000
    str r1, [r0]
#endif
    ldr r0, =0xe000ed08
    ldr r1, =ss_arch_vectors
    str r1, [r0]
    dsb
    isb
    bl ss_arch_init
    cpsie i
    svc #0
    udf #0

.section .text.exceptions,"ax",%progbits
/* Only the instrumented image pays for these calls. Hardware has
 * already stacked the caller-saved registers. Preserve LR and AAPCS
 * stack alignment; do not invoke a probe between TST and its branch. */
.macro measure_entry slot
#ifdef SS_BUDGET_TRACE
    push {r2,lr}
    movs r0, #\slot
    bl ss_arch_mask_enter
    pop {r2,lr}
#endif
.endm
.macro measure_exit
#ifdef SS_BUDGET_TRACE
    push {r2,lr}
    bl ss_arch_mask_leave
    pop {r2,lr}
#endif
.endm

.global SVC_Handler
.thumb_func
SVC_Handler:
    cpsid i
    tst lr, #4
    bne 1f
    /* First exception starts in privileged thread mode on MSP. */
    bl ss_arch_first
    ldr r2, =__msp_top
    msr msp, r2
    b restore
1:  measure_entry 0
    mrs r0, psp
    mov r1, lr
    push {r2,lr}
    bl ss_arch_svc
    cmp r0, #0
    pop {r2,lr}
    bne restore
    measure_exit
    cpsie i
    bx lr

.global SysTick_Handler
.thumb_func
SysTick_Handler:
    cpsid i
    measure_entry 1
#ifdef SS_DIRECT_TICK
    mrs r0, psp
    mov r1, lr
#endif
    push {r2,lr}
    bl ss_arch_tick
    pop {r2,lr}
    measure_exit
    cpsie i
    bx lr

.global PendSV_Handler
.thumb_func
PendSV_Handler:
    cpsid i
    measure_entry 2
    mrs r0, psp
    mov r1, lr
    push {r0,lr}
    bl ss_arch_check_stack
    cmp r0, #0
    pop {r0,lr}
    beq bad_stack
#ifdef __ARM_FP
    tst lr, #16
    it eq
    vstmdbeq r0!, {s16-s31}
#endif
    stmdb r0!, {r4-r11,lr}
#ifdef SS_MPU
    mov r1, lr
#endif
    bl ss_arch_switch
restore:
#ifdef SS_MPU
    /* AAPCS32 u64 result: r0 is the software frame, r1 is kernel-owned. */
    mov lr, r1
    ldmia r0!, {r4-r11}
    adds r0, #4
#else
    ldmia r0!, {r4-r11,lr}
#endif
#ifdef __ARM_FP
    tst lr, #16
    it eq
    vldmiaeq r0!, {s16-s31}
#ifdef SS_MPU
    /* A fresh basic frame has no FP state. Do not expose the previous
     * application's FP registers to its first floating point instruction. */
    beq 5f
    ldr r1, =fp_zero
    vldmia r1, {s0-s31}
    movs r1, #0
    vmsr fpscr, r1
5:
#endif
#endif
    msr psp, r0
    isb
    measure_exit
    cpsie i
    bx lr

bad_stack:
    /* r1 was caller-saved across ss_arch_check_stack. */
    mov r1, lr
    movs r2, #0
    b fault_entry

.global NMI_Handler, HardFault_Handler, MemManage_Handler
.global BusFault_Handler, UsageFault_Handler, DebugMon_Handler
.thumb_func
NMI_Handler:
.thumb_func
HardFault_Handler:
.thumb_func
MemManage_Handler:
.thumb_func
BusFault_Handler:
.thumb_func
UsageFault_Handler:
.thumb_func
DebugMon_Handler:
#ifdef __ARM_ARCH_8M_MAIN__
.global SecureFault_Handler
.thumb_func
SecureFault_Handler:
#endif
    cpsid i
    measure_entry 4
    tst lr, #4
    ite eq
    mrseq r0, msp
    mrsne r0, psp
    mov r1, lr
    mrs r2, ipsr
fault_entry:
    bl ss_arch_fault
    b restore

#ifdef SS_CYCLE_BUDGET
.global ss_budget_irq
.thumb_func
ss_budget_irq:
    cpsid i
    measure_entry 3
    push {r2,lr}
    bl ss_arch_budget
    pop {r2,lr}
    measure_exit
    cpsie i
    bx lr
#endif

.global ss_arch_irq
.thumb_func
ss_arch_irq:
    cpsid i
    measure_entry 5
    mrs r0, ipsr
    subs r0, r0, #16
    push {r2,lr}
    bl ss_platform_irq
    pop {r2,lr}
    measure_exit
    cpsie i
    bx lr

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
    cbz r1, .Lfill_return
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

#if defined(__ARM_FP) && defined(SS_MPU)
.section .rodata.fp_zero,"a",%progbits
.balign 8
fp_zero:
    .space 128,0
#endif
