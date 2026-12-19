/* QEMU-only AArch32, scalar integer threads, one CPU.
 * Enter in SVC (or Hyp on R52), use System mode for workers. */
.syntax unified
.arm
.section .boot,"ax",%progbits
.balign 32
.global _start
_start:
    b reset
    b fault
    b software
    b fault
    b fault
    b fault
    b interrupt
    b fault
reset:
    cpsid if
#ifdef MODEL_R52
    mrs r0, cpsr
    and r0, r0, #31
    cmp r0, #26
    bne svc_boot
    mov r0, #0
    mcr p15, 4, r0, c1, c1, 0
    mov r0, #3
    mcr p15, 4, r0, c14, c1, 0
    isb
    mov r0, #0xd3
    msr spsr_cxsf, r0
    adr r0, svc_boot
    msr elr_hyp, r0
    eret
#endif
svc_boot:
    mrc p15, 0, r0, c1, c0, 0
    bic r0, r0, #(1 << 13)
    mcr p15, 0, r0, c1, c0, 0
#ifdef MODEL_R52
    ldr r0, =_start
    mcr p15, 0, r0, c12, c0, 0
#endif
    isb
    cps #0x12
    ldr sp, =__irq_top
    cps #0x13
    ldr sp, =__boot_top
    ldr r0, =__bss_start
    ldr r1, =__bss_end
    mov r2, #0
1:  cmp r0, r1
    strlo r2, [r0], #4
    blo 1b
    bl ss_arch_start
    b fault

/* IRQ and SVC have distinct link semantics. The frame captures the
 * unbanked registers and the worker's bank of SP and LR. */
interrupt:
    sub lr, lr, #4
    b save
software:
    b fault
save:
    sub sp, sp, #16
    stmdb sp!, {r0-r12,lr}
    add r1, sp, #56
    stmia r1, {sp,lr}^
    nop
    mrs r2, spsr
    str r2, [sp,#64]
    mov r2, #0
    str r2, [sp,#68]
    mov r0, sp
    bl ss_arch_step
    add sp, sp, #72

.global ss_arch_restore
.type ss_arch_restore,%function
ss_arch_restore:
    ldr r1, [r0,#64]
    msr spsr_cxsf, r1
    add r1, r0, #56
    ldmia r1, {sp,lr}^
    nop
    ldr lr, [r0,#52]
    ldmia r0, {r0-r12}
    movs pc, lr

.global ss_arch_worker
.type ss_arch_worker,%function
ss_arch_worker:
    ldr r0, [r5]
    add r0, r0, #1
    str r0, [r5]
    b ss_arch_worker

fault:
    mov r0, #4
    adr r1, failure
    svc #0x123456
    mov r0, #0x18
    ldr r1, =0x20023
    svc #0x123456
    b .
failure: .asciz "SSRTOS ARCH EXCEPTION\n"
.balign 4
