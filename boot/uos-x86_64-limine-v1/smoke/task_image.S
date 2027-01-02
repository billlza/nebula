// Embedded as immutable data in the supervisor. Only the user address
// space gives this page execute permission.
.section .task_image,"a",@progbits
.balign 4096
.incbin "task.bin"
.fill 4096 - (. - .task_image), 1, 0xcc
.section .note.GNU-stack,"",@progbits
