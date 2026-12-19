/* Test image with the regular SSRTOS reset and exception entry points. */
ENTRY(Reset_Handler)
MEMORY {
    CODE (rx) : ORIGIN = CODE_BASE, LENGTH = 128K
    DATA (rw) : ORIGIN = RAM_BASE, LENGTH = 16K
}
SECTIONS {
    .vectors : { KEEP(*(.vectors)) } > CODE
    .text : ALIGN(4) { *(.text .text.*) } > CODE
    .rodata : ALIGN(4) { *(.rodata .rodata.*) } > CODE
    .data : ALIGN(8) {
        __data_start = .;
        *(.data .data.*)
        . = ALIGN(8); __data_end = .;
    } > DATA AT> CODE
    __data_load = LOADADDR(.data);
    .bss (NOLOAD) : ALIGN(16) {
        __bss_start = .;
        *(.bss .bss.* COMMON)
        . = ALIGN(16);
        __bss_end = .;
    } > DATA
    __msp_floor = ORIGIN(DATA) + LENGTH(DATA) - 8192;
    __msp_top = ORIGIN(DATA) + LENGTH(DATA);
    ASSERT(__bss_end <= __msp_floor, "M-profile test data exceeds 8K")
    /DISCARD/ : { *(.ARM.exidx* .ARM.extab* .eh_frame .comment) }
}
