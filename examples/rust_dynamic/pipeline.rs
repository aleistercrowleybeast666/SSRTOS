#![no_std]
include!(env!("SS_APP_CONFIG"));

use ss::dynamic::{Action, Allocation, Kind, Object, Worker};
use ss::{comm, Error, Result};

fn finish(code: u32) -> ! {
    #[cfg(ss_simulation)]
    ss::finish_test(code);
    #[cfg(not(ss_simulation))]
    loop {
        core::hint::black_box(code);
        let _ = ss::sleep(1000);
    }
}

fn filter() -> Result {
    let queue = Object {
        kind: Kind::Queue,
        ticket: comm::receive(IPC_ASSIGNMENT, 0)?,
    };
    let mut scratch = Allocation::allocate(17)?;
    if !matches!(Allocation::allocate(1), Err(Error::EXHAUSTED)) {
        return Err(Error::FAULT);
    }
    let data = scratch.bytes_mut()?;
    if data != [0u8; 17] {
        return Err(Error::FAULT);
    }
    for cell in data.iter_mut().take(8) {
        *cell = queue.apply_try(Action::Receive)? as u8;
    }
    let sum = data.iter().map(|&b| u32::from(b)).sum();
    scratch.release()?;
    if scratch.release() != Err(Error::STALE) || scratch.bytes_mut() != Err(Error::STALE) {
        return Err(Error::FAULT);
    }
    comm::send(IPC_RESULT, sum, 0)?;
    ss::notify(0, 1)
}

#[no_mangle]
pub extern "C" fn Pipeline_Worker() -> ! {
    if filter().is_err() {
        finish(1);
    }
    // All allocation guards have left scope before the nonreturning exit.
    ss::exit()
}

fn exchange(n: u32) -> Result {
    let queue = Object::create(Kind::Queue, 8)?;
    let semaphore = Object::create(Kind::Semaphore, 1)?;
    let timer = Object::create(Kind::Timer, 0)?;
    let mutex = Object::create(Kind::Mutex, 0)?;
    if Object::create(Kind::Queue, 8) != Err(Error::EXHAUSTED)
        || queue.apply_try(Action::Lock) != Err(Error::INVALID)
    {
        return Err(Error::FAULT);
    }

    mutex.apply_try(Action::Lock)?;
    if mutex.destroy() != Err(Error::BUSY) {
        return Err(Error::FAULT);
    }
    mutex.apply_try(Action::Unlock)?;
    semaphore.apply_try(Action::Give)?;
    semaphore.apply_try(Action::Take)?;
    timer.apply_try(Action::Periodic(1))?;
    ss::sleep(2)?;
    if timer.apply_try(Action::Poll)? == 0 {
        return Err(Error::FAULT);
    }
    timer.apply_try(Action::Cancel)?;
    for i in 0..8 {
        queue.apply_try(Action::Send(n + i))?;
    }

    comm::send(IPC_ASSIGNMENT, queue.ticket, 0)?;
    let worker = Worker::create(0, 2)?;
    ss::wait(50)?;
    if ss::take().map(|v| v.get()) != Some(1)
        || comm::receive(IPC_RESULT, 0)? != 8 * n + 28
        || worker.destroy() != Err(Error::STALE)
    {
        return Err(Error::FAULT);
    }
    for object in [semaphore, mutex, timer, queue] {
        object.destroy()?;
        if object.destroy() != Err(Error::STALE) {
            return Err(Error::FAULT);
        }
    }
    // Fill the whole quota and rely on normal scope exit to return it.
    let mut pad = Allocation::allocate(64)?;
    if pad.bytes_mut()?.iter().any(|&v| v != 0) {
        return Err(Error::FAULT);
    }
    pad.bytes_mut()?.fill(0xab);
    Ok(())
}

#[no_mangle]
pub extern "C" fn Pipeline_Run() -> ! {
    if Worker::create(1, 2) != Err(Error::INVALID) {
        finish(2);
    }
    for n in 1..=32 {
        if exchange(n).is_err() {
            finish(100 + n);
        }
    }
    finish(0);
}
