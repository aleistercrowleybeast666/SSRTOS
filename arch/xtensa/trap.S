/* LX7 exception entry. EXCM masks level 1 and disables window checks.
 * EXCSAVE1 points to a private 400-byte area above this CPU's kernel
 * stack. The other EXCSAVEs are private to masked levels. No nesting.
 * Unlike ABI spills, preemption must retain every live physical register,
 * including windows not yet evicted by CALL/ENTRY. */
.section .text.trap,"ax",@progbits

.macro save_bank base
    xsr.excsave1 a0
    .irp n,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
        s32i a\n, a0, \base + 4 * \n
    .endr
    rsr.excsave1 a1
    s32i a1, a0, \base
    wsr.excsave1 a0
    rsync
    rotw 4
.endm

.macro restore_bank base
    rsr.excsave2 a0
    .irp n,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
        l32i a\n, a0, \base + 4 * \n
    .endr
    l32i a0, a0, \base
    rotw 4
.endm

.macro save_special reg, off
    rsr.\reg a1
    s32i a1, a0, \off
.endm
.macro restore_special reg, off
    l32i a1, a0, \off
    wsr.\reg a1
.endm
.literal_position
.balign 4
.global ss_arch_trap_entry
.type ss_arch_trap_entry,@function
ss_arch_trap_entry:
    save_bank 0
    save_bank 64
    save_bank 128
    save_bank 192
    rsr.excsave1 a0
    save_special epc1, 256
    save_special ps, 260
    save_special windowbase, 264
    save_special windowstart, 268
    save_special sar, 272
    save_special lbeg, 276
    save_special lend, 280
    save_special lcount, 284
    rur.threadptr a1
    s32i a1, a0, 288
    save_special scompare1, 292
    save_special br, 296
    save_special acclo, 300
    save_special acchi, 304
    save_special m0, 308
    save_special m1, 312
    save_special m2, 316
    save_special m3, 320
    rur.fcr a1
    s32i a1, a0, 324
    rur.fsr a1
    s32i a1, a0, 328
    .irp n,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
        ssi f\n, a0, 332 + 4 * \n
    .endr
    movi a1, 0
    s32i a1, a0, 396
    wsr.windowbase a1
    rsync
    movi a2, 1
    wsr.windowstart a2
    rsr.prid a10
    extui a10, a10, 13, 1
    rsr.excsave1 a11
    rsr.exccause a12
    addi a1, a11, -48
    addi a4, a1, -12
    s32i a11, a4, 0
    movi a0, 0
    /* The kernel uses its own window chain. Allow normal ABI spills
     * while keeping all peripheral interrupts masked. */
    movi a2, 0x4000f
    wsr.ps a2
    rsync
    call8 ss_arch_trap
.size ss_arch_trap_entry, . - ss_arch_trap_entry

.balign 4
.global ss_arch_restore
.type ss_arch_restore,@function
ss_arch_restore:
    /* a10 is the return value of a windowed call8. */
    movi a2, 31
    wsr.ps a2
    rsync
    mov a0, a10
    wsr.excsave2 a0
    restore_special epc1, 256
    restore_special sar, 272
    restore_special lbeg, 276
    restore_special lend, 280
    restore_special lcount, 284
    l32i a1, a0, 288
    wur.threadptr a1
    restore_special scompare1, 292
    restore_special br, 296
    restore_special acclo, 300
    restore_special acchi, 304
    restore_special m0, 308
    restore_special m1, 312
    restore_special m2, 316
    restore_special m3, 320
    l32i a1, a0, 324
    wur.fcr a1
    l32i a1, a0, 328
    wur.fsr a1
    .irp n,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
        lsi f\n, a0, 332 + 4 * \n
    .endr
    restore_special windowstart, 268
    restore_special ps, 260
    restore_special windowbase, 264
    rsync
    restore_bank 0
    restore_bank 64
    restore_bank 128
    restore_bank 192
    rsync
    rfe
.size ss_arch_restore, . - ss_arch_restore

.balign 4
.global ss_arch_start_thread
.type ss_arch_start_thread,@function
ss_arch_start_thread:
    callx8 a2
    call8 ss_kernel_thread_exit
.Lhalt:
    waiti 15
    j .Lhalt
.size ss_arch_start_thread, . - ss_arch_start_thread

/* Small trusted control operations called from Rust. The CPU only
 * unmasks the two level-1 inputs when RFE returns into a thread. */
.section .text.cpu,"ax",@progbits
.balign 4
.global ss_arch_enable
ss_arch_enable:
    entry a1,32
    movi a2, 6
    wsr.intenable a2
    rsync
    retw

.balign 4
.global ss_arch_wait
ss_arch_wait:
    entry a1,32
    waiti 0
    retw

.balign 4
.global ss_arch_sync
ss_arch_sync:
    entry a1,32
    memw
    retw

.balign 4
.global ss_arch_mask
ss_arch_mask:
    entry a1,32
    rsil a2,15
    retw

.balign 4
.global ss_arch_halt
ss_arch_halt:
    entry a1,32
.Lforever:
    waiti 15
    j .Lforever
.section .note.GNU-stack,"",@progbits
