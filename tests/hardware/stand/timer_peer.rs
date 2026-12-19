#![no_std]
include!(env!("SS_APP_CONFIG"));

use ss::driver::{Device, TimerField};

// Deliberately use the same public device number without a grant. A new
// publication means all six operations were refused on that iteration.
#[no_mangle]
pub extern "C" fn Peer_Run() -> ! {
    let timer = Device(0);
    loop {
        if timer.timer() != Err(ss::Error::DENIED)
            || timer.timer_configure(500) != Err(ss::Error::DENIED)
            || timer.timer_run(false) != Err(ss::Error::DENIED)
            || timer.timer_reset() != Err(ss::Error::DENIED)
            || timer.timer_query(TimerField::Running) != Err(ss::Error::DENIED)
            || timer.pwm(1, 10) != Err(ss::Error::DENIED)
            || ss::app::write(PORT_CHECKED, 0x5353_5443).is_err()
            || ss::sleep(4).is_err()
        {
            loop {
                let _ = ss::sleep(100);
            }
        }
    }
}
