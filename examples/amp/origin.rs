#![no_std]
include!(env!("SS_APP_CONFIG"));
include!("probe.rs");

#[no_mangle]
pub extern "C" fn Origin_Probe() -> ! {
    require(
        ss::thread_id() == 1 && unsafe { ss_arch_cpu_id() } == 0,
        0x10,
    );
    require(ss::notify(0, 0x20).is_ok(), 0x11);
    check_interrupted_registers(0)
}

#[no_mangle]
pub extern "C" fn Origin_Run() -> ! {
    require(
        ss::thread_id() == 0 && unsafe { ss_arch_cpu_id() } == 0,
        0x12,
    );
    require(
        ss::wait(50).is_ok() && ss::take().map(|v| v.get()) == Some(0x20),
        0x13,
    );
    require(ss::notify(2, 1) == Err(ss::Error::DENIED), 0x14);
    require(ss::app::wait(PORT_RESPONSE, 3) == Err(ss::Error::TIMEOUT), 0x15);
    require(ss::app::read(PORT_REQUEST).is_err(), 0x16);
    let begin = ss::now();
    for word in 1u32..=512 {
        let d = ss::app::write(PORT_REQUEST, word).unwrap_or_else(|_| finish(0x17));
        require(d.delivered == 1 && d.failed == 0, 0x18);
        require(ss::app::wait(PORT_RESPONSE, 100).is_ok(), 0x19);
        let response = ss::app::read(PORT_RESPONSE).unwrap_or_else(|_| finish(0x1a));
        require(
            response.value == word.rotate_left(11) ^ 0xa5b6_0001 && response.sequence == word,
            0x1b,
        );
        require(response.generation == 1, 0x1c);
    }
    require(
        ss::now().wrapping_sub(begin) > 3 && CHECKS.load(Ordering::Relaxed) > 20,
        0x1d,
    );
    require(unsafe { ss_arch_ipi_count() } > 0, 0x1e);
    finish(0)
}
