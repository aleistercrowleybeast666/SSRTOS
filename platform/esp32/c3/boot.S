/* ESP32-C3 RAM-loaded image. The ROM (or QEMU ELF loader) places both
 * segments at their runtime addresses. Do not copy through the IRAM alias. */
.section .text.boot,"ax",@progbits
.option push
.option norelax
.balign 4
.globl _start
.type _start,@function
_start:
    csrci mstatus, 8
    la gp, __global_pointer$
    la sp, __kernel_top
    csrw mscratch, sp
    la t0, __vectors
    ori t0, t0, 1
    csrw mtvec, t0
    la t0, __bss_start
    la t1, __bss_end
.Lzero:
    bgeu t0, t1, .Lboot
    sw zero, 0(t0)
    addi t0, t0, 4
    j .Lzero
.Lboot:
    li a0, 0
    call ss_arch_boot
    j ss_arch_restore
.size _start, . - _start

.option norvc
.balign 256
.globl __vectors
__vectors:
.rept 32
    j ss_arch_trap_entry
.endr
.option pop
