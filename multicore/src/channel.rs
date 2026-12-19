//! Shared RAM primitives. Only the endpoints returned by an exclusive split
//! can publish or consume slots. No spin lock, allocation or raw pointer.
use core::sync::atomic::{
    fence, AtomicU32,
    Ordering::{AcqRel, Acquire, Relaxed, Release, SeqCst},
};
use ss_core::{Ss, SsResult};

/// Implementations must order normal-memory updates before the IPI device,
/// and must signal an already pending interrupt without clearing it.
pub trait Doorbell {
    fn raise(&self);
}

#[repr(C, align(64))]
struct Line(AtomicU32);

/// Event flags. Coalescing is intentional. Several senders can update one
/// receiver. The receiver acknowledges a level IPI before taking the bits.
#[repr(C, align(64))]
pub struct Signals(AtomicU32);
impl Signals {
    pub const fn new() -> Self {
        Self(AtomicU32::new(0))
    }
    pub fn post(&self, bits: u32, ipi: &impl Doorbell) -> Ss {
        if bits == 0 {
            return Err(SsResult::Invalid);
        }
        self.0.fetch_or(bits, Release);
        fence(SeqCst);
        ipi.raise();
        Ok(())
    }
    pub fn take(&self) -> u32 {
        self.0.swap(0, AcqRel)
    }
}
impl Default for Signals {
    fn default() -> Self {
        Self::new()
    }
}

/// Single-word state always has a declared initial value. This primitive
/// provides the latest sample, not an event count or ordered delivery.
#[repr(C, align(64))]
pub struct State(AtomicU32);
pub struct Publisher<'a>(&'a State);
impl State {
    pub const fn new(initial: u32) -> Self {
        Self(AtomicU32::new(initial))
    }
    pub fn split(&mut self) -> (Publisher<'_>, &State) {
        (Publisher(self), self)
    }
    pub fn load(&self) -> u32 {
        self.0.load(Acquire)
    }
}
impl Publisher<'_> {
    pub fn publish(&mut self, word: u32) {
        self.0 .0.store(word, Release)
    }
}

/// Fixed blocks of W u32 words. Cursors are measured in blocks. Each cursor
/// has a separate cache line. One-block and full-capacity queues work even
/// when the 32-bit cursors wrap. N must divide 2^32.
#[repr(C, align(64))]
pub struct Pool<const N: usize, const W: usize> {
    head: Line,
    tail: Line,
    slots: [[AtomicU32; W]; N],
}
pub type Queue<const N: usize> = Pool<N, 1>;
pub struct Sender<'a, const N: usize, const W: usize>(&'a Pool<N, W>);
pub struct Receiver<'a, const N: usize, const W: usize>(&'a Pool<N, W>);
impl<const N: usize, const W: usize> Pool<N, W> {
    pub const fn new() -> Self {
        assert!(N.is_power_of_two() && N <= 32768 && W > 0 && W <= 256);
        Self {
            head: Line(AtomicU32::new(0)),
            tail: Line(AtomicU32::new(0)),
            slots: [const { [const { AtomicU32::new(0) }; W] }; N],
        }
    }
    pub fn split(&mut self) -> (Sender<'_, N, W>, Receiver<'_, N, W>) {
        (Sender(self), Receiver(self))
    }
    /// Requires both peers to stop and relinquish all endpoints and leases.
    pub fn reset(&mut self) {
        *self.head.0.get_mut() = 0;
        *self.tail.0.get_mut() = 0;
        for slot in &mut self.slots {
            for word in slot {
                *word.get_mut() = 0
            }
        }
    }
}
impl<const N: usize, const W: usize> Default for Pool<N, W> {
    fn default() -> Self {
        Self::new()
    }
}

/// Dropping an unpublished lease cancels the reservation. A subsequent
/// writer must initialize the entire slot before it can be sent.
#[must_use]
pub struct WriteLease<'a, const N: usize, const W: usize> {
    pool: &'a Pool<N, W>,
    cursor: u32,
    filled: usize,
}
#[must_use]
pub struct ReadLease<'a, const N: usize, const W: usize> {
    pool: &'a Pool<N, W>,
    cursor: u32,
}
impl<const N: usize, const W: usize> Sender<'_, N, W> {
    pub fn reserve(&mut self) -> Ss<WriteLease<'_, N, W>> {
        let pool = self.0;
        let cursor = pool.head.0.load(Relaxed);
        if cursor.wrapping_sub(pool.tail.0.load(Acquire)) >= N as u32 {
            return Err(SsResult::Full);
        }
        Ok(WriteLease {
            pool,
            cursor,
            filled: 0,
        })
    }
    pub fn send(&mut self, data: &[u32; W]) -> Ss {
        let mut block = self.reserve()?;
        for &word in data {
            block.push(word)?;
        }
        block.publish()
    }
}
impl<const N: usize, const W: usize> WriteLease<'_, N, W> {
    pub fn push(&mut self, word: u32) -> Ss {
        if self.filled == W {
            return Err(SsResult::Full);
        }
        self.pool.slots[self.cursor as usize & (N - 1)][self.filled].store(word, Relaxed);
        self.filled += 1;
        Ok(())
    }
    pub fn publish(self) -> Ss {
        if self.filled != W {
            return Err(SsResult::Invalid);
        }
        self.pool.head.0.store(self.cursor.wrapping_add(1), Release);
        Ok(())
    }
}
impl<const N: usize, const W: usize> Receiver<'_, N, W> {
    pub fn pending(&self) -> bool {
        self.0.head.0.load(Acquire) != self.0.tail.0.load(Relaxed)
    }
    pub fn acquire(&mut self) -> Ss<ReadLease<'_, N, W>> {
        let pool = self.0;
        let cursor = pool.tail.0.load(Relaxed);
        let distance = pool.head.0.load(Acquire).wrapping_sub(cursor);
        if distance == 0 {
            return Err(SsResult::Empty);
        }
        if distance > N as u32 {
            return Err(SsResult::Fault);
        }
        Ok(ReadLease { pool, cursor })
    }
    pub fn receive(&mut self) -> Ss<[u32; W]> {
        let lease = self.acquire()?;
        Ok(core::array::from_fn(|i| lease.words()[i].load(Relaxed)))
    }
}
impl<const N: usize, const W: usize> ReadLease<'_, N, W> {
    fn words(&self) -> &[AtomicU32; W] {
        &self.pool.slots[self.cursor as usize & (N - 1)]
    }
    pub fn read(&self, index: usize) -> Ss<u32> {
        self.words()
            .get(index)
            .map(|a| a.load(Relaxed))
            .ok_or(SsResult::Invalid)
    }
}
impl<const N: usize, const W: usize> Drop for ReadLease<'_, N, W> {
    fn drop(&mut self) {
        self.pool.tail.0.store(self.cursor.wrapping_add(1), Release)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        thread,
        time::{Duration, Instant},
    };
    #[test]
    fn wrap_full_cancel_reuse_and_ownership() {
        let mut p = Pool::<2, 2>::new();
        *p.head.0.get_mut() = u32::MAX;
        *p.tail.0.get_mut() = u32::MAX;
        let (mut tx, mut rx) = p.split();
        let mut b = tx.reserve().unwrap();
        b.push(9).unwrap();
        assert!(matches!(rx.acquire(), Err(SsResult::Empty)));
        assert_eq!(b.publish(), Err(SsResult::Invalid));
        tx.send(&[1, 2]).unwrap();
        tx.send(&[3, 4]).unwrap();
        let first = rx.acquire().unwrap();
        assert_eq!(first.read(0), Ok(1));
        assert_eq!(first.read(2), Err(SsResult::Invalid));
        assert_eq!(tx.send(&[5, 6]), Err(SsResult::Full));
        drop(first);
        tx.send(&[5, 6]).unwrap();
        assert_eq!(rx.receive(), Ok([3, 4]));
        assert_eq!(rx.receive(), Ok([5, 6]));
        assert_eq!(rx.receive(), Err(SsResult::Empty));
        tx.send(&[7, 8]).unwrap();
        p.reset();
        let (_, mut rx) = p.split();
        assert_eq!(rx.receive(), Err(SsResult::Empty));
        assert_eq!(core::mem::size_of::<Pool<1, 1>>(), 192);
        assert_eq!(core::mem::size_of::<Signals>(), 64);
    }

    struct Bell(AtomicU32);
    impl Doorbell for Bell {
        fn raise(&self) {
            self.0.fetch_add(1, Relaxed);
        }
    }
    #[test]
    fn concurrent_coalescing_preserves_each_set_bit() {
        let bell = Bell(AtomicU32::new(0));
        let flags = Signals::new();
        assert_eq!(flags.post(0, &bell), Err(SsResult::Invalid));
        const POSTS: u32 = if cfg!(miri) { 32 } else { 1000 };
        let mut seen = 0;
        thread::scope(|s| {
            for bit in 0..16 {
                let flags = &flags;
                let bell = &bell;
                s.spawn(move || {
                    for _ in 0..POSTS {
                        flags.post(1 << bit, bell).unwrap()
                    }
                });
                seen |= flags.take();
            }
        });
        seen |= flags.take();
        assert_eq!(seen, 65535);
        assert_eq!(flags.take(), 0);
        assert_eq!(bell.0.load(Relaxed), 16 * POSTS);
    }

    #[test]
    fn concurrent_fifo_ordering_and_state() {
        const PACKETS: u32 = if cfg!(miri) { 512 } else { 100_000 };
        let mut channel = Pool::<8, 4>::new();
        let mut state = State::new(0);
        let (mut tx, mut rx) = channel.split();
        let (mut writer, latest) = state.split();
        let deadline = Instant::now() + Duration::from_secs(30);
        thread::scope(|s| {
            s.spawn(move || {
                for i in 1u32..=PACKETS {
                    writer.publish(i);
                    let packet = [i, !i, i.rotate_left(9), i ^ 0x98765432];
                    loop {
                        match tx.send(&packet) {
                            Ok(()) => break,
                            Err(SsResult::Full) => {
                                assert!(Instant::now() < deadline);
                                thread::yield_now();
                            }
                            Err(e) => panic!("send {e:?}"),
                        }
                    }
                }
            });
            for i in 1u32..=PACKETS {
                let packet = loop {
                    match rx.receive() {
                        Ok(value) => break value,
                        Err(SsResult::Empty) => {
                            assert!(Instant::now() < deadline);
                            thread::yield_now();
                        }
                        Err(e) => panic!("receive {e:?}"),
                    }
                };
                assert_eq!(packet, [i, !i, i.rotate_left(9), i ^ 0x98765432]);
                assert!(latest.load() >= i);
            }
        });
        assert_eq!(state.load(), PACKETS);
    }
}
