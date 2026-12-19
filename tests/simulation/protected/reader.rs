#![no_std]
include!(env!("SS_APP_CONFIG"));

#[no_mangle]
pub extern "C" fn reader_main() {
    loop {
        let _ = ss::app::write(PORT_STATUS, 0xa55a);
        let _ = ss::sleep(120);
    }
}
