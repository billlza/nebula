OUTPUT_FORMAT(elf64-x86-64)
OUTPUT_ARCH(i386:x86-64)
ENTRY(_start)

PHDRS {
    text PT_LOAD FLAGS(5);
    rodata PT_LOAD FLAGS(4);
    data PT_LOAD FLAGS(6);
}

SECTIONS {
    . = 0xffffffff80000000;
    .text : {
        KEEP(*(.text.start))
        *(.text .text.*)
    } :text

    . = ALIGN(4096);
    .rodata : { *(.rodata .rodata.*) } :rodata
    .boot_tables : { KEEP(*(.boot_tables)) } :rodata

    . = ALIGN(4096);
    .limine_requests : {
        KEEP(*(.limine.start))
        KEEP(*(.limine.base))
        KEEP(*(.limine.stack))
        KEEP(*(.limine.map))
        KEEP(*(.limine.hhdm))
        KEEP(*(.limine.end))
    } :data
    .bss (NOLOAD) : { *(.bss .bss.*) } :data

    .symtab 0 : { *(.symtab) }
    .strtab 0 : { *(.strtab) }
    .shstrtab 0 : { *(.shstrtab) }
    /DISCARD/ : { *(.note.GNU-stack .comment) }

    ASSERT(_start == ADDR(.text), "bad image entry")
    ASSERT(DEFINED(__nebula_uos_payload_entry_v1), "missing Nebula payload")
    ASSERT(SIZEOF(.limine_requests) == 224, "bad Limine request extent")
    ASSERT(SIZEOF(.boot_tables) == 20, "bad GDT/IDT pointer extent")
    ASSERT(SIZEOF(.bss) == 8864, "bad bootstrap CPU state extent")
}
