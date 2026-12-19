/* FD21C RevC4.6: CH32V305RBT6 has 128KiB Flash and 32KiB SRAM.
 * Startup symbol/section contract follows the pinned WCH D8C startup.
 * Flash is linked at the reset mapping alias 0x00000000 (WCH SDK convention).
 * There is no secondary software bootloader reservation in this image. */
ENTRY(_start)
MEMORY
{
    FLASH (rx) : ORIGIN = 0x00000000, LENGTH = 128K
    RAM (xrw)  : ORIGIN = 0x20000000, LENGTH = 32K
}
__stack_size = 4096;
PROVIDE(_stack_size = __stack_size);

SECTIONS
{
    .init :
    {
        . = ALIGN(4);
        _sinit = .;
        KEEP(*(.init))
        . = ALIGN(4);
        _einit = .;
    } > FLASH
    .vector :
    {
        . = ALIGN(4);
        KEEP(*(.vector))
        . = ALIGN(64);
    } > FLASH
    .text :
    {
        . = ALIGN(4);
        *(.text .text.* .gnu.linkonce.t.*)
        *(.rodata .rodata.* .gnu.linkonce.r.*)
        . = ALIGN(4);
        _etext = .;
        _eitcm = .;
    } > FLASH
    /* C-only firmware: no implicit runtime constructors are executed. */
    .unsupported_runtime :
    {
        *(.init_array .init_array.* .preinit_array .preinit_array.*)
        *(.fini_array .fini_array.* .ctors .ctors.* .dtors .dtors.*)
    } > FLASH
    .data :
    {
        . = ALIGN(4);
        _data_vma = .;
        *(.data .data.* .gnu.linkonce.d.*)
        . = ALIGN(8);
        PROVIDE(__global_pointer$ = . + 0x800);
        *(.sdata .sdata.* .sdata2.* .gnu.linkonce.s.*)
        *(.srodata .srodata.*)
        . = ALIGN(4);
        _edata = .;
    } > RAM AT > FLASH
    _data_lma = LOADADDR(.data);
    _flash_end = LOADADDR(.data) + SIZEOF(.data);
    .bss (NOLOAD) :
    {
        . = ALIGN(4);
        _sbss = .;
        *(.sbss .sbss.* .gnu.linkonce.sb.*)
        *(.bss .bss.* .gnu.linkonce.b.* COMMON)
        . = ALIGN(4);
        _ebss = .;
    } > RAM
    _end = _ebss;
    PROVIDE(end = _end);
    .stack ORIGIN(RAM) + LENGTH(RAM) - __stack_size (NOLOAD) :
    {
        . = ALIGN(16);
        _susrstack = .;
        _heap_end = .;
        . += __stack_size;
        _eusrstack = .;
    } > RAM
    /DISCARD/ : { *(.comment .note.GNU-stack) }
}
ASSERT(_flash_end <= ORIGIN(FLASH) + LENGTH(FLASH), "CH32V305RB Flash overflow")
ASSERT(_ebss <= _susrstack, "CH32V305RB RAM overlaps reserved stack")
ASSERT(_eusrstack == ORIGIN(RAM) + LENGTH(RAM), "Stack alignment/size mismatch")
ASSERT(SIZEOF(.unsupported_runtime) == 0, "C++ constructors need an explicit runtime")
/* The protocol uses bounded static buffers. Accidental heap/stdio pulls are
 * build errors, including all floating printf/scanf support. */
ASSERT(!DEFINED(malloc) && !DEFINED(calloc) && !DEFINED(realloc), "Heap allocation is forbidden")
ASSERT(!DEFINED(printf) && !DEFINED(vfprintf) && !DEFINED(_printf_float) && !DEFINED(_scanf_float), "Formatted/float stdio is forbidden")
