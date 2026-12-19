/* Standalone scheduler probes. CODE_BASE is selected by the test driver. */
ENTRY(_start)
MEMORY {
    MODEL (rwx) : ORIGIN = CODE_BASE, LENGTH = 256K
}
SECTIONS {
    .text : ALIGN(32) { KEEP(*(.boot)) *(.text .text.*) } > MODEL
    .rodata : ALIGN(16) { *(.rodata .rodata.* .srodata .srodata.*) } > MODEL
    .data : ALIGN(16) {
        *(.data .data.*)
        PROVIDE(__global_pointer$ = . + 0x800);
        *(.sdata .sdata.*)
    } > MODEL
    .bss (NOLOAD) : ALIGN(16) {
        __bss_start = .;
        *(.bss .bss.* .sbss .sbss.* COMMON)
        . = ALIGN(16);
        __bss_end = .;
    } > MODEL
    .stacks (NOLOAD) : ALIGN(16) {
        . += 16K; __irq_top = .;
        . += 16K; __boot_top = .;
    } > MODEL
    /DISCARD/ : { *(.ARM.exidx* .ARM.extab* .eh_frame .comment) }
}
