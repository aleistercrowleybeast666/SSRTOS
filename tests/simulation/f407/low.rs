#![no_std]
extern "C" {
    fn Probe_Busy();
    fn Probe_Clobber();
}

#[no_mangle]
pub extern "C" fn probe_low() {
    unsafe { Probe_Busy() };
    if ss::thread_id() == 1 {
        let _ = ss::notify(0, 0x41);
    }
    loop {
        unsafe { Probe_Clobber() };
    }
}
