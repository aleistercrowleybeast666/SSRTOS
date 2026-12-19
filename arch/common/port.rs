//! Two distinct, statically assigned CPUs own the writer and reader of each
//! lane. Interrupts are masked whenever either endpoint is accessed. The
//! only shared mutable payload lives inside ss_amp's atomic block channel.
use super::*;
use ss_amp::channel::{Pool, Receiver, Sender};

pub(super) trait Link: Sync {
    unsafe fn split(&'static self);
    unsafe fn send(&self, word: u32, now: u64) -> Ss;
    unsafe fn read(&self) -> Ss<[u32; 5]>;
    unsafe fn pending(&self) -> bool;
}
struct Writer<const N: usize> {
    tx: Sender<'static, N, 5>,
    sequence: u32,
}
pub(super) struct Lane<const N: usize> {
    pool: Cell<Pool<N, 5>>,
    sender: Cell<Option<Writer<N>>>,
    receiver: Cell<Option<Receiver<'static, N, 5>>>,
}
impl<const N: usize> Lane<N> {
    pub(super) const fn new() -> Self {
        Self {
            pool: Cell::new(Pool::new()),
            sender: Cell::new(None),
            receiver: Cell::new(None),
        }
    }
}
impl<const N: usize> Link for Lane<N> {
    unsafe fn split(&'static self) {
        let (tx, rx) = (&mut *self.pool.0.get()).split();
        *self.sender.0.get() = Some(Writer { tx, sequence: 0 });
        *self.receiver.0.get() = Some(rx);
    }
    unsafe fn send(&self, word: u32, now: u64) -> Ss {
        let w = (*self.sender.0.get()).as_mut().unwrap();
        let next = w.sequence.checked_add(1).ok_or(SsResult::Exhausted)?;
        w.tx.send(&[word, next, now as u32, (now >> 32) as u32, 1])?;
        w.sequence = next;
        Ok(())
    }
    unsafe fn read(&self) -> Ss<[u32; 5]> {
        (*self.receiver.0.get()).as_mut().unwrap().receive()
    }
    unsafe fn pending(&self) -> bool {
        (*self.receiver.0.get()).as_ref().unwrap().pending()
    }
}
pub(super) struct Route {
    pub src: (u8, u32),
    pub dst: (u8, u32),
    pub channel: &'static dyn Link,
}
impl Processor {
    pub(super) fn port(&mut self, op: u32, id: usize, f: &Frame) -> Ss<u32> {
        let app = JOBS[id].app;
        let key = (app, f.r[ARG]);
        let ptr = f.r[ARG + 1];
        let (i, route) = ROUTES
            .iter()
            .enumerate()
            .find(|(_, r)| if op == 40 { r.src == key } else { r.dst == key })
            .ok_or(SsResult::Denied)?;
        // The binding and the route are generated together and validated.
        // One non-nestable handler on the owning CPU serializes all calls.
        if MAP.owner(app)? != self.local.cpu() {
            return Err(SsResult::Denied);
        }
        match op {
            40 => {
                let reply = f.r[ARG + 2];
                check_words(id, f, reply, 3)?;
                let result = unsafe { route.channel.send(ptr, self.elapsed) };
                let mask = 1u32 << i;
                let data = match result {
                    Ok(()) => [mask, 0, 0],
                    Err(e) => [0, mask, e as u32],
                };
                copy_words(reply, &data);
                result?;
                board::notify(usize::from(MAP.owner(route.dst.0)?), mask)?;
            }
            41 => {
                check_words(id, f, ptr, 5)?;
                let data = unsafe { route.channel.read() }?;
                copy_words(ptr, &data);
                // A burst can generate just one IPI. Continue waking waiters
                // while this queue still contains committed blocks.
                if unsafe { route.channel.pending() } {
                    self.local.wake_one(i as u16);
                }
            }
            42 => {
                if !unsafe { route.channel.pending() } {
                    self.local.block(i as u16, ptr)?;
                    self.blocked[id] = true;
                }
            }
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }
    pub(super) fn interrupt(&mut self, mut bits: u32) {
        self.ipis = self.ipis.saturating_add(1);
        while bits != 0 {
            let i = bits.trailing_zeros() as usize;
            bits &= bits - 1;
            let r = &ROUTES[i];
            if MAP.owner(r.dst.0) != Ok(self.local.cpu()) {
                board::finish(0x501)
            }
            if unsafe { r.channel.pending() } {
                self.local.wake_one(i as u16);
            }
        }
    }
}
