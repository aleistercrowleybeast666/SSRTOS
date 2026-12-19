/* QEMU virt, -bios none. 16 KiB of kernel stack per hart. */
.section .text.boot,"ax",@progbits
.option push
.option norelax
.globl _start
.type _start,@function
_start:
    csrci mstatus, 8
    csrw mie, zero
    csrr a0, mhartid
    li t0, 2
    bgeu a0, t0, .Lpark
    la gp, __global_pointer$
    la sp, __kernel_top
    slli t0, a0, 14
    sub sp, sp, t0
    csrw mscratch, sp
    la t0, ss_arch_trap_entry
    csrw mtvec, t0
    bnez a0, .Lsecondary
    la t0, __data_load
    la t1, __data_start
    la t2, __data_end
.Ldata:
    bgeu t1, t2, .Lclear
    lw t3, 0(t0)
    sw t3, 0(t1)
    addi t0, t0, 4
    addi t1, t1, 4
    j .Ldata
.Lclear:
    la t0, __bss_start
    la t1, __bss_end
.Lzero:
    bgeu t0, t1, .Lcall
    sw zero, 0(t0)
    addi t0, t0, 4
    j .Lzero
.Lcall:
    call ss_arch_boot
    j ss_arch_restore
.Lsecondary:
    la t0, __boot_word
    li t1, 0x53534254
.Lready:
    lw t2, 0(t0)
    bne t2, t1, .Lready
    fence r, rw
    j .Lcall
.Lpark:
    wfi
    j .Lpark
.size _start, . - _start
.option pop
