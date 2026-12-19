#![no_std]
include!(env!("SS_APP_CONFIG"));

// A sequence gap or a publisher restart begins a fresh filter history.
// Input age is checked by the queue. Never refresh an old output on timeout.
#[no_mangle]
pub extern "C" fn Estimate_Run() {
    let mut history: Option<(u32, u32, u32)> = None;
    loop {
        if ss::app::wait(PORT_RAW, 30).is_err() {
            history = None;
            continue;
        }
        let Ok(sample) = ss::app::read(PORT_RAW) else {
            history = None;
            continue;
        };
        if !(400..=900).contains(&sample.value) {
            history = None;
            continue;
        }
        let estimate = match history {
            Some((last, owner, sequence))
                if owner == sample.generation && sequence.wrapping_add(1) == sample.sequence =>
            {
                (last * 3 + sample.value + 2) / 4
            }
            _ => sample.value,
        };
        history = Some((estimate, sample.generation, sample.sequence));
        let _ = ss::app::write(PORT_FILTERED, estimate);
    }
}
