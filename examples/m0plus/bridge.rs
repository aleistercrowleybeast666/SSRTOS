#![no_std]

// The queue and event stay inside one application. Exercise four-argument
// SVC dispatch and delivery to a waiting, higher-priority thread.
const SAMPLES: u16 = 0;
const READY: u16 = 1;

fn finish(code: u32) -> ! {
    #[cfg(ss_simulation)]
    ss::finish_test(code);
    #[cfg(not(ss_simulation))]
    loop {
        core::hint::black_box(code);
        let _ = ss::sleep(1000);
    }
}

#[no_mangle]
pub extern "C" fn Bridge_Receive() -> ! {
    if ss::thread_id() != 0 || ss::wait(20).is_err() || ss::take().map(|n| n.get()) != Some(0x42) {
        finish(1);
    }
    let mut seq = 0u32;
    loop {
        if ss::comm::wait(READY, 3, true, true, 20).is_err()
            || ss::comm::receive(SAMPLES, 20) != Ok(seq)
        {
            finish(2);
        }
        seq = seq.wrapping_add(1);
        #[cfg(ss_simulation)]
        if seq == 128 {
            finish(0);
        }
    }
}

#[no_mangle]
pub extern "C" fn Bridge_Send() -> ! {
    if ss::thread_id() != 1 || ss::notify(0, 0x42).is_err() {
        finish(3);
    }
    let mut seq = 0u32;
    loop {
        if ss::sleep(1).is_err()
            || ss::comm::send(SAMPLES, seq, 20).is_err()
            || ss::comm::post(READY, 1).is_err()
            || ss::comm::post(READY, 2).is_err()
        {
            finish(4);
        }
        seq = seq.wrapping_add(1);
    }
}
