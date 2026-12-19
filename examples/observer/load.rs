#![no_std]

#[no_mangle]
pub extern "C" fn Load_Run() -> ! {
    if ss::service::debug_publish() != Err(ss::Error::DENIED) {
        #[cfg(ss_simulation)]
        ss::finish_test(4);
        #[cfg(not(ss_simulation))]
        loop {
            let _ = ss::sleep(500);
        }
    }
    // Deliberately use the full reservation. No GPIO or physical device.
    loop {
        core::hint::spin_loop();
    }
}
