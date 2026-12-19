#![no_std]
include!(env!("SS_APP_CONFIG"));

#[no_mangle]
pub extern "C" fn filter_main() {
    let mut mean = 0u32;
    loop {
        if let Ok(input) = ss::app::read(PORT_SAMPLE) {
            if input.value <= 4095 {
                mean = (mean + input.value) / 2;
                core::hint::black_box(mean);
            }
        }
        let _ = ss::complete();
    }
}
