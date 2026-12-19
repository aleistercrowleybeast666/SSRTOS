/* No stack traffic, no yield. Each PSP and each marker must survive
 * asynchronous preemption. The test includes a non-sleeping idle stand-in. */
.syntax unified
.thumb
.section .text.worker,"ax",%progbits
.global ss_arch_worker
.thumb_func
ss_arch_worker:
#ifdef __ARM_FP
    vmov s0, r4
    vmov s15, r6
    vmov s16, r8
    vmov s31, r11
#endif
    /* Interrupt both word-aligned and double-word-aligned SPs. No calls. */
    movs r3, #1
    tst r4, r3
    beq 1f
    sub sp, #4
1:
.global ss_worker_spin
ss_worker_spin:
    ldr r0, [r5]
    adds r0, #1
    str r0, [r5]
    b ss_worker_spin
.global ss_worker_end
ss_worker_end:
