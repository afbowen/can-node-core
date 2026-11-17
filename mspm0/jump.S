.syntax unified
.cpu cortex-m0plus
.thumb
.section .text.hw_jump,"ax",%progbits
.global hw_jump
.type hw_jump,%function
.thumb_func
hw_jump:
    msr msp, r0
    cpsie i
    bx r1
.size hw_jump, .-hw_jump
