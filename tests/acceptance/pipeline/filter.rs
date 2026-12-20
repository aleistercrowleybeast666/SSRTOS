#![no_std]
include!(env!("SS_APP_CONFIG"));

#[no_mangle]
pub extern "C" fn filter_main() {
    let mut mean = 0u32;
    loop {
        let Ok(sample) = ss::app::read(PORT_SAMPLE) else {
            return;
        };
        if sample.value > 4095 {
            return;
        }
        mean = (mean + sample.value) / 2;
        let Ok(report) = ss::app::write(PORT_AVERAGE, mean) else {
            return;
        };
        if report.delivered != 2 || report.failed != 0 || ss::complete().is_err() {
            return;
        }
    }
}
