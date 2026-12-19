#![no_std]
include!(env!("SS_APP_CONFIG"));

#[no_mangle]
pub extern "C" fn filter_main() {
    let mut filtered = 0u32;
    loop {
        if let Ok(sample) = ss::app::read(PORT_READING) {
            filtered = filtered / 2 + sample.value / 2;
            core::hint::black_box(filtered);
        }
        let _ = ss::sleep(10);
    }
}
