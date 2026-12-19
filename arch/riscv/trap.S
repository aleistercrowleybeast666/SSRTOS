/* RV32 / RV64 bare machine traps. mscratch is the top of a private trap stack.
 * No nested interrupts. Spill integer state before calling the Rust kernel.
 * Frame layout is asserted by the caller. Integer width defaults to RV32. */
.section .text.trap,"ax",@progbits
.option push
.option norelax

.ifdef SS_RV64
.set SS_REGBYTES, 8
.macro ss_store reg, slot
    sd \reg, (\slot * SS_REGBYTES)(sp)
.endm
.macro ss_load reg, slot
    ld \reg, (\slot * SS_REGBYTES)(sp)
.endm
.else
.set SS_REGBYTES, 4
.macro ss_store reg, slot
    sw \reg, (\slot * SS_REGBYTES)(sp)
.endm
.macro ss_load reg, slot
    lw \reg, (\slot * SS_REGBYTES)(sp)
.endm
.endif

.balign 4
.globl ss_arch_trap_entry
.type ss_arch_trap_entry,@function
ss_arch_trap_entry:
    csrrw sp, mscratch, sp
    addi sp, sp, -(36 * SS_REGBYTES)
    ss_store zero, 0
    ss_store ra, 1
    ss_store gp, 3
    ss_store tp, 4
    ss_store t0, 5
    ss_store t1, 6
    ss_store t2, 7
    ss_store s0, 8
    ss_store s1, 9
    ss_store a0, 10
    ss_store a1, 11
    ss_store a2, 12
    ss_store a3, 13
    ss_store a4, 14
    ss_store a5, 15
    ss_store a6, 16
    ss_store a7, 17
    ss_store s2, 18
    ss_store s3, 19
    ss_store s4, 20
    ss_store s5, 21
    ss_store s6, 22
    ss_store s7, 23
    ss_store s8, 24
    ss_store s9, 25
    ss_store s10, 26
    ss_store s11, 27
    ss_store t3, 28
    ss_store t4, 29
    ss_store t5, 30
    ss_store t6, 31
    csrr t0, mscratch
    ss_store t0, 2
    csrr t0, mepc
    ss_store t0, 32
    csrr t0, mstatus
    ss_store t0, 33
    ss_store zero, 34
    ss_store zero, 35
    la gp, __global_pointer$
    csrr a0, mhartid
    mv a1, sp
    csrr a2, mcause
    call ss_arch_trap
    addi sp, sp, (36 * SS_REGBYTES)
    csrw mscratch, sp
    j ss_arch_restore
.size ss_arch_trap_entry, . - ss_arch_trap_entry

.balign 4
.globl ss_arch_restore
.type ss_arch_restore,@function
ss_arch_restore:
    mv sp, a0
    ss_load t0, 32
    csrw mepc, t0
    ss_load t0, 33
    csrw mstatus, t0
    ss_load ra, 1
    ss_load gp, 3
    ss_load tp, 4
    ss_load t0, 5
    ss_load t1, 6
    ss_load t2, 7
    ss_load s0, 8
    ss_load s1, 9
    ss_load a0, 10
    ss_load a1, 11
    ss_load a2, 12
    ss_load a3, 13
    ss_load a4, 14
    ss_load a5, 15
    ss_load a6, 16
    ss_load a7, 17
    ss_load s2, 18
    ss_load s3, 19
    ss_load s4, 20
    ss_load s5, 21
    ss_load s6, 22
    ss_load s7, 23
    ss_load s8, 24
    ss_load s9, 25
    ss_load s10, 26
    ss_load s11, 27
    ss_load t3, 28
    ss_load t4, 29
    ss_load t5, 30
    ss_load t6, 31
    ss_load sp, 2
    mret
.size ss_arch_restore, . - ss_arch_restore
.purgem ss_load
.purgem ss_store
.option pop
