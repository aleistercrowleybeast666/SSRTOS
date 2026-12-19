#![no_std]
include!(env!("SS_APP_CONFIG"));

#[no_mangle]
pub extern "C" fn filter_main() {
    let mut filtered = 0u32;
    #[cfg(ss_simulation)]
    let mut last = 0;
    loop {
        if let Ok(sample) = ss::app::read(PORT_READING) {
            filtered = filtered / 2 + sample.value / 2;
            core::hint::black_box(filtered);
            #[cfg(ss_simulation)]
            {
                if sample.sequence != sample.value
                    || sample.sequence < last
                    || sample.generation != 1
                {
                    ss::finish_test(1);
                }
                last = sample.sequence;
                if sample.sequence >= 12 {
                    ss::finish_test(u32::from(filtered == 0 || filtered > sample.value));
                }
            }
        }
        let _ = ss::sleep(10);
    }
}
