#![no_std]
include!(env!("SS_APP_CONFIG"));
extern "C" {
    fn Origin_GetChecks() -> u32;
    fn ss_arch_cpu_id() -> u32;
    fn ss_arch_ipi_count() -> u32;
    #[cfg(ss_simulation)]
    fn ss_arch_simulation_end(code: u32) -> !;
}
fn finish(code: u32) -> ! {
    #[cfg(ss_simulation)]
    unsafe {
        ss_arch_simulation_end(code)
    }
    #[cfg(not(ss_simulation))]
    loop {
        core::hint::black_box(code);
        let _ = ss::sleep(1000);
    }
}
fn require(ok: bool, code: u32) {
    if !ok {
        finish(code)
    }
}
#[no_mangle]
pub extern "C" fn Origin_Run() -> ! {
    require(
        ss::thread_id() == 0 && unsafe { ss_arch_cpu_id() } == 0,
        0x11,
    );
    require(
        ss::wait(100).is_ok() && ss::take().map(|v| v.get()) == Some(32),
        0x12,
    );
    require(ss::notify(2, 1) == Err(ss::Error::DENIED), 0x13);
    require(
        ss::app::wait(PORT_RESPONSE, 3) == Err(ss::Error::TIMEOUT),
        0x14,
    );
    let begin = ss::now();
    for word in 1u32..=256 {
        let d = ss::app::write(PORT_REQUEST, word).unwrap_or_else(|_| finish(0x15));
        require(d.delivered == 1 && d.failed == 0, 0x16);
        require(ss::app::wait(PORT_RESPONSE, 100).is_ok(), 0x17);
        let received = ss::app::read(PORT_RESPONSE).unwrap_or_else(|_| finish(0x18));
        require(
            received.value == word.rotate_left(11) ^ 0xa5b6_0001 && received.sequence == word,
            0x19,
        );
        require(received.generation == 1, 0x1a);
        if word.is_multiple_of(16) {
            require(ss::sleep(1).is_ok(), 0x1b);
        }
    }
    require(ss::now().wrapping_sub(begin) >= 16, 0x1c);
    require(unsafe { Origin_GetChecks() } > 16, 0x1d);
    require(unsafe { ss_arch_ipi_count() } > 0, 0x1e);
    finish(0)
}
