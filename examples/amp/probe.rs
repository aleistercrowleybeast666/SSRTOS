// Simulation-only diagnostics. No semihosting or access to host files.
use core::sync::atomic::{AtomicU32, Ordering};
static CHECKS: AtomicU32 = AtomicU32::new(0);

extern "C" {
    fn ss_arch_simulation_end(code: u32) -> !;
    fn ss_arch_cpu_id() -> u32;
    fn ss_arch_ipi_count() -> u32;
}

fn finish(code: u32) -> ! {
    unsafe { ss_arch_simulation_end(code) }
}

fn require(ok: bool, code: u32) {
    if !ok {
        finish(code);
    }
}

fn check_interrupted_registers(hart: u32) -> ! {
    // Live caller- and callee-saved registers in an interrupted loop.
    let pattern = 0x6351_4000 | hart;
    loop {
        let (a, b, c, d): (u32, u32, u32, u32);
        unsafe {
            core::arch::asm!(
                "li t0, 700",
                "2: addi t0, t0, -1",
                "bnez t0, 2b",
                out("t0") _,
                inout("s3") pattern => a, inout("s10") !pattern => b,
                inout("a5") pattern.rotate_right(5) => c,
                inout("t3") pattern.reverse_bits() => d, options(nostack,nomem)
            )
        }
        require(
            a == pattern
                && b == !pattern
                && c == pattern.rotate_right(5)
                && d == pattern.reverse_bits(),
            0x80 + hart,
        );
        CHECKS.fetch_add(1, Ordering::Relaxed);
    }
}
