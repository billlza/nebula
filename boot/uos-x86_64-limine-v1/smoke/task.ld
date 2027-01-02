OUTPUT_FORMAT(elf64-x86-64)
OUTPUT_ARCH(i386:x86-64)
ENTRY(__nebula_uos_payload_entry_v1)

SECTIONS {
    . = 0x400000;
    .task : {
        /* A five-byte near jump to the audited entry, regardless of clang's
           choice of text subsection. No loader or dynamic relocations. */
        BYTE(0xe9)
        LONG(__nebula_uos_payload_entry_v1 - 0x400005)
        *(.text .text.*)
        *(.rodata .rodata.*)
    }
    .symtab 0 : { *(.symtab) }
    .strtab 0 : { *(.strtab) }
    .shstrtab 0 : { *(.shstrtab) }
    /DISCARD/ : { *(.note.GNU-stack .comment) }
    ASSERT(DEFINED(__nebula_uos_payload_entry_v1), "missing user entry")
    ASSERT(__nebula_uos_payload_entry_v1 >= 0x400005, "entry before user text")
    ASSERT(__nebula_uos_payload_entry_v1 < 0x400000 + SIZEOF(.task), "entry beyond user text")
    ASSERT(SIZEOF(.task) <= 4096, "task exceeds its executable page")
}
