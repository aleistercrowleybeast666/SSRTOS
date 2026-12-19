#![no_std]
include!(env!("SS_APP_CONFIG"));
include!("probe.rs");

#[no_mangle]
pub extern "C" fn Worker_Probe() -> ! {
    require(
        ss::thread_id() == 3 && unsafe { ss_arch_cpu_id() } == 1,
        0x21,
    );
    check_interrupted_registers(1)
}

#[no_mangle]
pub extern "C" fn Worker_Run() -> ! {
    require(
        ss::thread_id() == 2 && unsafe { ss_arch_cpu_id() } == 1,
        0x22,
    );
    for word in 1u32..=512 {
        require(ss::app::wait(PORT_INPUT, 100).is_ok(), 0x23);
        let request = ss::app::read(PORT_INPUT).unwrap_or_else(|_| finish(0x24));
        require(request.sequence == word && request.value == word, 0x25);
        if word == 512 {
            require(
                unsafe { ss_arch_ipi_count() } > 0 && CHECKS.load(Ordering::Relaxed) > 20,
                0x26,
            );
        }
        let reply = request.value.rotate_left(11) ^ 0xa5b6_0001;
        let d = ss::app::write(PORT_RESULT, reply).unwrap_or_else(|_| finish(0x27));
        require(d.delivered == 2 && d.failed == 0, 0x28);
    }
    loop {
        let _ = ss::sleep(200);
    }
}
