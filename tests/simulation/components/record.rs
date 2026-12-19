#![no_std]
#![deny(unsafe_code)]
include!(env!("SS_APP_CONFIG"));

pub fn process(value: u32) -> u32 { value + 100 }

#[allow(unsafe_code)]
#[no_mangle]
pub extern "C" fn record_main() {
    loop {
        if ss::app::wait(PORT_INPUT, u32::MAX).is_ok() {
            if let Ok(m) = ss::app::read(PORT_INPUT) {
                let _ = ss::app::write(PORT_ECHO, process(m.value));
            }
        }
    }
}
