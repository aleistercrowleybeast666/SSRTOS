/* ESP32-S3 ROM-loaded IRAM. In direct ELF tests CPU1 enters through the
 * same PC and waits on an initialized data word outside BSS. */
.section .text.boot,"ax",@progbits
.global _start
.type _start,@function
.align 4
_start:
    j .Lsetup
    .literal_position
.Lsetup:
    rsil a2, 15
    movi a2, 31
    wsr.ps a2
    rsync
    movi a2, 0
    wsr.intenable a2
    wsr.windowbase a2
    rsync
    movi a2, 1
    wsr.windowstart a2
    wsr.cpenable a2
    /* Match ROM for S32C1I on internal DRAM even when the ELF loader
     * bypasses ROM. A raw CPU reset can leave ATOMCTL at 0x28. */
    movi a2, 0x15
    wsr.atomctl a2
    movi a2, __vectors
    wsr.vecbase a2
    rsync
    rsr.prid a10
    extui a10, a10, 13, 1
    bnez a10, .Lsecond
    movi a4, __bss_start
    movi a5, __bss_end
    movi a2, 0
.Lclear:
    bgeu a4, a5, .Lfirst
    s32i a2, a4, 0
    addi a4, a4, 4
    j .Lclear
.Lfirst:
    memw
    movi a2, __kernel_top
    j .Lstack
.Lsecond:
    movi a4, __boot_word
    movi a5, 0x53535232
.Lspin:
    memw
    l32i a2, a4, 0
    bne a2, a5, .Lspin
    memw
    movi a2, __kernel_top - 16384
.Lstack:
    addmi a2, a2, -512
    addi a2, a2, 112
    wsr.excsave1 a2
    /* Reserve the entire 400-byte hardware frame and 48-byte root. */
    addi a1, a2, -48
    addi a4, a1, -12
    s32i a2, a4, 0
    movi a0, 0
    movi a2, 0x4000f
    wsr.ps a2
    rsync
    call8 ss_arch_boot
    j ss_arch_restore
.size _start, . - _start

.section .data.boot,"aw",@progbits
.balign 4
.global __boot_word
__boot_word:
    .long 0
.section .note.GNU-stack,"",@progbits
