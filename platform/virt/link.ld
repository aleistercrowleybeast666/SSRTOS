OUTPUT_ARCH(riscv)
ENTRY(_start)
MEMORY {
    CODE (rx) : ORIGIN = 0x80000000, LENGTH = 1M
    RAM (rw) : ORIGIN = 0x80100000, LENGTH = 1M
}
PHDRS {
    code PT_LOAD FLAGS(5);
    constant PT_LOAD FLAGS(4);
    rw PT_LOAD FLAGS(6);
    stack PT_GNU_STACK FLAGS(6);
}
SECTIONS {
    .text : ALIGN(4) { KEEP(*(.text.boot)) KEEP(*(.text.trap)) *(.text .text.*) . = ALIGN(4); } > CODE :code
    .ss_config : ALIGN(4) { KEEP(*(.ss.config)) } > CODE :constant
    .ss_tasks : ALIGN(4) { KEEP(*(.ss.tasks)) } > CODE :constant
    .rodata : ALIGN(4) { *(.rodata .rodata.* .srodata .srodata.*) . = ALIGN(4); } > CODE :constant
    .data : ALIGN(16) {
        __data_start = .;
        __global_pointer$ = . + 0x800;
        *(.sdata .sdata.* .data .data.*)
        . = ALIGN(4);
        __data_end = .;
    } > RAM AT> CODE :rw
    __data_load = LOADADDR(.data);
    .bss (NOLOAD) : ALIGN(64) {
        __bss_start = .;
        *(.bss .bss.* .sbss .sbss.* COMMON)
        . = ALIGN(16);
        __bss_end = .;
        __boot_word = .;
        . += 16;
    } > RAM :rw
    .stacks (NOLOAD) : ALIGN(16) {
        __stacks_start = .;
        KEEP(*(.ss.stacks))
        __stacks_end = .;
    } > RAM :rw
    __kernel_top = ORIGIN(RAM) + LENGTH(RAM);
    __kernel_bottom = __kernel_top - 32768;
    ASSERT(__stacks_end <= __kernel_bottom, "kernel stacks overlap RAM")
    /DISCARD/ : { *(.eh_frame .eh_frame_hdr .comment) }
}
