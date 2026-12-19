#![no_std]

// At the first dispatch primary is sleeping on a notification. Repeatedly
// check registers in a busy lower-priority thread across timer interrupts.
fn probe(value: u32) -> bool {
    let (a, b, c): (u32, u32, u32);
    unsafe {
        core::arch::asm!(
            "li t0, 1500",
            "2: addi t0, t0, -1",
            "bnez t0, 2b",
            out("t0") _,
            inout("s3") value => a,
            inout("s10") !value => b,
            inout("a4") value.rotate_left(11) => c,options(nostack,nomem)
        )
    }
    a == value && b == !value && c == value.rotate_left(11)
}
#[no_mangle]
pub extern "C" fn Work_Run() -> ! {
    // The high thread must resume before this syscall-free span ends.
    // At 1 ns per instruction in the deterministic simulation this spans
    // at least four ticks. A cooperative scheduler fails this assertion.
    #[cfg(ss_simulation)]
    {
        unsafe {
            core::arch::asm!("li t0, 2200000", "2: addi t0, t0, -1",
                             "bnez t0, 2b", out("t0") _, options(nomem, nostack));
        }
        assert!(ss::now() >= 3);
    }
    let mut state = 0x2854_731au32;
    loop {
        if ss::thread_id() != 1 || !probe(state) {
            panic!()
        }
        state = state.wrapping_add(17);
        if let Some(m) = ss::take() {
            if ss::notify(0, m.get() ^ 0x55aa_0000).is_err() {
                panic!()
            }
        }
    }
}
