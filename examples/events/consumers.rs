#![no_std]

use ss::comm;
include!(env!("SS_APP_CONFIG"));

fn fail(code: u32) -> ! {
    #[cfg(ss_simulation)]
    ss::finish_test(code);
    #[cfg(not(ss_simulation))]
    loop {
        core::hint::black_box(code);
        let _ = ss::sleep(1000);
    }
}

#[no_mangle]
pub extern "C" fn Control_Run() -> ! {
    loop {
        if comm::wait(IPC_COMMAND, 1 << 31, true, true, ss::FOREVER).is_err()
            || comm::give(IPC_HANDLED).is_err()
        {
            fail(20);
        }
    }
}

#[no_mangle]
pub extern "C" fn Recorder_Run() -> ! {
    loop {
        // The control thread consumes command before the WaitSet snapshot.
        // The outgoing link has already used command to set audit bits 0..1.
        if comm::wait_set(IPC_WATCH, ss::FOREVER) != Ok(2)
            || comm::wait(IPC_AUDIT, 7, true, true, 0).is_err()
            || comm::wait_set(IPC_WATCH, 0) != Err(ss::Error::WOULD_BLOCK)
            || comm::give(IPC_HANDLED).is_err()
        {
            fail(21);
        }
    }
}
