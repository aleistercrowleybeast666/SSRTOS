OUTPUT_ARCH(riscv)
ENTRY(_start)
MEMORY {
    IRAM (rx) : ORIGIN = 0x40380000, LENGTH = 128K
    DRAM (rw) : ORIGIN = 0x3FCA0000, LENGTH = 128K
}
PHDRS {
    code PT_LOAD FLAGS(5);
    ram PT_LOAD FLAGS(6);
    stack PT_GNU_STACK FLAGS(6);
}
SECTIONS {
    .text : ALIGN(256) {
        KEEP(*(.text.boot)) KEEP(*(.text.trap))
        *(.text .text.*)
        . = ALIGN(16);
    } > IRAM :code
    .ss_config : ALIGN(4) { KEEP(*(.ss.config)) } > DRAM :ram
    .ss_tasks : ALIGN(4) { KEEP(*(.ss.tasks)) } > DRAM :ram
    .rodata : ALIGN(4) { *(.rodata .rodata.* .srodata .srodata.*) } > DRAM :ram
    .data : ALIGN(16) {
        __global_pointer$ = . + 0x800;
        *(.sdata .sdata.* .data .data.*)
        . = ALIGN(16);
    } > DRAM :ram
    .bss (NOLOAD) : ALIGN(16) {
        __bss_start = .;
        *(.bss .bss.* .sbss .sbss.* COMMON)
        . = ALIGN(16);
        __bss_end = .;
    } > DRAM :ram
    .stacks (NOLOAD) : ALIGN(16) {
        __stacks_start = .;
        KEEP(*(.ss.stacks))
        __stacks_end = .;
    } > DRAM :ram
    __kernel_top = ORIGIN(DRAM) + LENGTH(DRAM);
    __kernel_bottom = __kernel_top - 16384;
    ASSERT(__stacks_end <= __kernel_bottom, "kernel stack overlaps application RAM")
    ASSERT(ORIGIN(IRAM) + LENGTH(IRAM) - 0x700000 <= ORIGIN(DRAM), "C3 aliases overlap")
    /DISCARD/ : { *(.eh_frame .eh_frame_hdr .comment) }
}
