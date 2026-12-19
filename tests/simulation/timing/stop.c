void stop_main(void)
{
    for (;;)
    {
        __asm__ volatile("nop");
    }
}
