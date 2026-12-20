/* No cooperation. Only the kernel can withdraw this CPU supply. */
void Spinner_Run(void)
{
    for (;;) { __asm__ volatile("nop"); }
}
