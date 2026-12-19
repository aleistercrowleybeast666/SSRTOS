#![no_std]
use ss::comm::{self, Block};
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

fn check_spare() -> ss::Result {
    {
        let mut block = Block::acquire(IPC_SPARE)?;
        let data = block.bytes_mut()?;
        if data.len() != 16 || data[15] != 0 {
            fail(21);
        }
        data[15] = 0x34;
    }
    let mut again = Block::acquire(IPC_SPARE)?;
    if again.bytes_mut()?[15] != 0 {
        fail(22);
    }
    again.release()?;
    if again.release() != Err(ss::Error::STALE) {
        fail(23);
    }
    Ok(())
}

fn exchange(sequence: u32) -> ss::Result {
    if comm::wait_set(IPC_READY, ss::FOREVER)? != 1 {
        fail(24);
    }
    let mut block = Block::receive(IPC_SAMPLES)?;
    let data = block.bytes_mut()?;
    if data.len() != 64
        || data[..4] != sequence.to_le_bytes()
        || data[4..8] != (data.as_ptr() as u32).to_le_bytes()
    {
        fail(25);
    }
    for (i, b) in data.iter_mut().enumerate().skip(8) {
        if *b != (sequence as u8).wrapping_add(i as u8) {
            fail(26);
        }
        *b ^= 0x5a;
    }
    block.send(THREAD_SOURCE_RUN)?;
    if block.bytes_mut().err() != Some(ss::Error::STALE) {
        fail(27);
    }
    Ok(())
}

#[no_mangle]
pub extern "C" fn Transform_Run() -> ! {
    if check_spare().is_err() {
        fail(20);
    }
    let mut sequence = 0u32;
    loop {
        if exchange(sequence).is_err() {
            fail(28);
        }
        sequence = sequence.wrapping_add(1);
    }
}
