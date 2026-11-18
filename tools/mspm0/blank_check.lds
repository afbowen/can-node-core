/* All loadable bytes are SRAM. The lower SRAM holds the blank map. */
ENTRY(_start)
MEMORY
{
    RESULTS (rw) : ORIGIN = 0x20200000, LENGTH = 0x11000
    CODE (rwx) : ORIGIN = 0x20211000, LENGTH = 0xef00
}
SECTIONS
{
    .results (NOLOAD) : { KEEP(*(.results)) } > RESULTS
    .text : { __code_start = .; *(.text*) *(.ramfunc*) *(.rodata*) } > CODE
    .data : { *(.data*) } > CODE
    .bss (NOLOAD) : { *(.bss*) *(COMMON) } > CODE
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) }
}
