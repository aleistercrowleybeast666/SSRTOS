/* Xtensa LX7 windowed ABI. Each slot is 64 bytes. The base four words
 * belong below the callee SP. Additional words grow down from the previous
 * SP recorded by the preceding spill. The bottom frame gets a sentinel SP
 * at thread creation. These handlers use no heap or global scratch area. */
.section .text.vectors,"ax",@progbits
.global __vectors
__vectors:
.macro spill_base spreg
    s32e a0, \spreg, -16
    s32e a1, \spreg, -12
    s32e a2, \spreg, -8
    s32e a3, \spreg, -4
.endm
.macro fill_base spreg
    l32e a1, \spreg, -12
    l32e a0, \spreg, -16
    l32e a3, \spreg, -4
    l32e a2, \spreg, -8
.endm
ss_window_spill4:
    spill_base a5
    rfwo
.org 0x40
ss_window_fill4:
    fill_base a5
    rfwu
.org 0x80
ss_window_spill8:
    spill_base a9
    l32e a0, a1, -12
    s32e a7, a0, -20
    s32e a6, a0, -24
    s32e a5, a0, -28
    s32e a4, a0, -32
    rfwo
.org 0xc0
ss_window_fill8:
    fill_base a9
    l32e a4, a1, -12
    l32e a7, a4, -20
    l32e a6, a4, -24
    l32e a5, a4, -28
    l32e a4, a4, -32
    rfwu
.org 0x100
ss_window_spill12:
    spill_base a13
    l32e a0, a1, -12
    s32e a11, a0, -20
    s32e a10, a0, -24
    s32e a9, a0, -28
    s32e a8, a0, -32
    s32e a7, a0, -36
    s32e a6, a0, -40
    s32e a5, a0, -44
    s32e a4, a0, -48
    rfwo
.org 0x140
ss_window_fill12:
    fill_base a13
    l32e a4, a1, -12
    l32e a11, a4, -20
    l32e a10, a4, -24
    l32e a9, a4, -28
    l32e a8, a4, -32
    l32e a7, a4, -36
    l32e a6, a4, -40
    l32e a5, a4, -44
    l32e a4, a4, -48
    rfwu
/* Unsupported interrupt levels stay masked. Never fall through into
 * another vector after an unexpected NMI, double exception or debug trap. */
.org 0x180
    j ss_arch_stop
.org 0x1c0
    j ss_arch_stop
.org 0x200
    j ss_arch_stop
.org 0x240
    j ss_arch_stop
.org 0x280
    j ss_arch_stop
.org 0x2c0
    j ss_arch_stop
.org 0x300
.global ss_arch_kernel_vector
ss_arch_kernel_vector:
    j ss_arch_trap_entry
.org 0x340
.global ss_arch_user_vector
ss_arch_user_vector:
    j ss_arch_trap_entry
.org 0x3c0
ss_arch_stop:
    waiti 15
    j ss_arch_stop
.org 0x400
.section .note.GNU-stack,"",@progbits
