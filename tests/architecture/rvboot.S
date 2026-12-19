/* QEMU virt. One hart, no firmware. The interrupted SP always belongs to
 * a worker. mscratch holds the independent IRQ stack until trap entry. */
.section .boot,"ax",@progbits
.option push
.option norelax
.globl _start
.type _start,@function
_start:
    csrci mstatus, 8
    csrw mie, zero
    la sp, __boot_top
    la gp, __global_pointer$
    la t0, __irq_top
    csrw mscratch, t0
    la t0, ss_arch_trap_entry
    csrw mtvec, t0
    la t0, __bss_start
    la t1, __bss_end
1:  bgeu t0, t1, 2f
    sw zero, 0(t0)
    addi t0, t0, 4
    j 1b
2:  call ss_arch_start
    j 2b
.size _start, . - _start
.option norvc
.balign 4
.globl ss_arch_worker
.type ss_arch_worker,@function
ss_arch_worker:
    lw t0, 0(s1)
    addi t0, t0, 1
    sw t0, 0(s1)
    j ss_arch_worker
.size ss_arch_worker, . - ss_arch_worker
.option pop
