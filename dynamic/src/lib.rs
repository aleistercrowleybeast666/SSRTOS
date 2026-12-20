//! Optional Standard-only bounded allocation. Never linked in static profiles.
#![no_std]
#![forbid(unsafe_code)]

use ss_comm::{Overflow, Queue, Semaphore};
use ss_core::{Ss, SsResult, Tick};
use ss_kernel::{Timer, NONE};

const LAST_GENERATION: u32 = (1 << 22) - 1;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub enum Domain {
    Heap = 1,
    Thread = 2,
    Object = 3,
}
#[derive(Clone, Copy, Debug)]
pub struct Quota {
    pub first: usize,
    pub count: usize,
}
impl Quota {
    fn range<const N: usize>(self) -> Ss<core::ops::Range<usize>> {
        if self.first > N || self.count > N - self.first {
            return Err(SsResult::Invalid);
        }
        Ok(self.first..self.first + self.count)
    }
}
#[derive(Clone, Copy)]
struct Cell<T: Copy> {
    owner: u8,
    generation: u32,
    value: Option<T>,
}
pub struct Slots<T: Copy, const N: usize> {
    kind: Domain,
    slots: [Cell<T>; N],
}
impl<T: Copy, const N: usize> Slots<T, N> {
    pub const fn new(kind: Domain) -> Self {
        assert!(N <= 256);
        Self {
            kind,
            slots: [Cell {
                owner: NONE,
                generation: 0,
                value: None,
            }; N],
        }
    }
    pub fn allocate(&mut self, owner: u8, range: Quota, value: T) -> Ss<u32> {
        if owner == NONE {
            return Err(SsResult::Invalid);
        }
        for i in range.range::<N>()? {
            let slot = &mut self.slots[i];
            if slot.value.is_none() && slot.generation < LAST_GENERATION {
                slot.owner = owner;
                slot.generation += 1;
                slot.value = Some(value);
                return Ok((self.kind as u32) << 30 | slot.generation << 8 | i as u32);
            }
        }
        Err(SsResult::Exhausted)
    }
    fn slot(&mut self, caller: u8, ticket: u32) -> Ss<&mut Cell<T>> {
        if ticket >> 30 != self.kind as u32 {
            return Err(SsResult::Invalid);
        }
        let item = self
            .slots
            .get_mut((ticket & 255) as usize)
            .ok_or(SsResult::Invalid)?;
        if item.value.is_none() || item.generation != (ticket >> 8) & LAST_GENERATION {
            return Err(SsResult::Stale);
        }
        if item.owner != caller {
            return Err(SsResult::Denied);
        }
        Ok(item)
    }
    pub fn get(&mut self, caller: u8, ticket: u32) -> Ss<&mut T> {
        self.slot(caller, ticket)?
            .value
            .as_mut()
            .ok_or(SsResult::Stale)
    }
    pub fn free(&mut self, caller: u8, ticket: u32) -> Ss<T> {
        self.slot(caller, ticket)?
            .value
            .take()
            .ok_or(SsResult::Stale)
    }
    pub fn discard(&mut self, caller: u8, index: usize) -> Ss {
        let item = self.slots.get_mut(index).ok_or(SsResult::Invalid)?;
        if item.owner != caller {
            return Err(SsResult::Denied);
        }
        item.value.take().ok_or(SsResult::Stale)?;
        Ok(())
    }
    pub fn reclaim(&mut self, owner: u8) {
        for c in &mut self.slots {
            if c.owner == owner {
                c.value = None;
            }
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Span {
    pub offset: u32,
    pub bytes: u32,
}

/// First fit within one statically assigned address range. Storage is held
/// outside the book to avoid creating Rust aliases to live C allocations.
impl<const N: usize> Slots<Span, N> {
    fn skip_overlaps(&self, start: u32, end: u32) -> Ss<u32> {
        let mut next = start;
        for c in &self.slots {
            if let Some(span) = c.value {
                let high = span.offset.checked_add(span.bytes).ok_or(SsResult::Fault)?;
                if span.offset < end && start < high {
                    next = next.max(high);
                }
            }
        }
        Ok(next)
    }

    pub fn reserve(&mut self, owner: u8, range: Quota, bank: Span, size: u32) -> Ss<(u32, Span)> {
        if self.kind != Domain::Heap || size == 0 || !bank.offset.is_multiple_of(8) {
            return Err(SsResult::Invalid);
        }
        let need = size.checked_add(7).ok_or(SsResult::Overflow)? & !7;
        let end = bank
            .offset
            .checked_add(bank.bytes)
            .ok_or(SsResult::Invalid)?;
        let mut start = bank.offset;
        // Each change of start steps past at least one live interval.
        for _ in 0..=N {
            if start > end || need > end - start {
                return Err(SsResult::Exhausted);
            }
            let next = self.skip_overlaps(start, start + need)?;
            if next == start {
                let segment = Span {
                    offset: start,
                    bytes: need,
                };
                let ticket = self.allocate(owner, range, segment)?;
                return Ok((ticket, segment));
            }
            start = next;
        }
        Err(SsResult::Exhausted)
    }
}
#[derive(Clone, Copy)]
pub enum Object {
    Semaphore(Semaphore),
    Mutex { holder: u8, poison: bool },
    Queue(Queue<u32, 8>),
    Timer(Timer),
}
impl Object {
    pub fn create(kind: u32, arg: u32) -> Ss<Self> {
        match (kind, arg) {
            (1, 1..=65535) => Ok(Self::Semaphore(Semaphore::new(0, arg as u16)?)),
            (2, 0) => Ok(Self::Mutex {
                holder: NONE,
                poison: false,
            }),
            (3, 8) => Ok(Self::Queue(Queue::new(Overflow::Reject))),
            (4, 0) => Ok(Self::Timer(Timer::default())),
            _ => Err(SsResult::Invalid),
        }
    }
    pub fn busy(&self) -> bool {
        matches!(self,Self::Mutex{holder,..} if *holder!=NONE)
    }
    fn mutex_operation(holder: &mut u8, poison: &mut bool, thread: u8, op: u32) -> Ss {
        match op {
            1 if *holder == thread => Err(SsResult::Deadlock),
            1 if *holder != NONE => Err(SsResult::WouldBlock),
            1 => {
                *holder = thread;
                if *poison {
                    Err(SsResult::OwnerDied)
                } else {
                    Ok(())
                }
            }
            2 | 3 if *holder != thread => Err(SsResult::Denied),
            2 => {
                *holder = NONE;
                Ok(())
            }
            3 => {
                *poison = false;
                Ok(())
            }
            _ => Err(SsResult::Invalid),
        }
    }

    fn timer_operation(t: &mut Timer, op: u32, arg: u32, now: Tick) -> Ss<u32> {
        match op {
            1 => t.arm(now, arg, 0)?,
            2 => return Ok(t.poll(now)),
            3 => t.cancel(),
            4 if arg > 0 => t.arm(now, arg, arg)?,
            _ => return Err(SsResult::Invalid),
        }
        Ok(0)
    }

    pub fn apply(&mut self, thread: u8, op: u32, arg: u32, now: Tick) -> Ss<u32> {
        if thread == NONE {
            return Err(SsResult::Context);
        }
        match (self, op) {
            (Self::Semaphore(s), 1) => s.give()?,
            (Self::Semaphore(s), 2) => s.take()?,
            (Self::Mutex { holder, poison }, _) => {
                Self::mutex_operation(holder, poison, thread, op)?;
            }
            (Self::Queue(q), 1) => {
                q.push(arg)?;
            }
            (Self::Queue(q), 2) => return q.pop(),
            (Self::Timer(t), _) => return Self::timer_operation(t, op, arg, now),
            _ => return Err(SsResult::Invalid),
        }
        Ok(0)
    }
}
impl<const N: usize> Slots<Object, N> {
    pub fn abandon(&mut self, thread: u8) {
        for slot in &mut self.slots {
            if let Some(Object::Mutex { holder, poison }) = &mut slot.value {
                if *holder == thread {
                    *holder = NONE;
                    *poison = true;
                }
            }
        }
    }
    pub fn destroy(&mut self, owner: u8, token: u32) -> Ss {
        if self.get(owner, token)?.busy() {
            return Err(SsResult::Busy);
        }
        self.free(owner, token)?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fragmentation_reuse_and_overflow() {
        let mut h = Slots::<Span, 4>::new(Domain::Heap);
        let q = Quota { first: 0, count: 4 };
        let bank = Span {
            offset: 16,
            bytes: 48,
        };
        let (a, first) = h.reserve(0, q, bank, 9).unwrap();
        let (b, _) = h.reserve(0, q, bank, 1).unwrap();
        let (c, _) = h.reserve(0, q, bank, 24).unwrap();
        assert_eq!(h.free(1, a), Err(SsResult::Denied));
        assert_eq!(h.reserve(0, q, bank, 1), Err(SsResult::Exhausted));
        h.free(0, a).unwrap();
        assert_eq!(h.free(0, a), Err(SsResult::Stale));
        let (_, reused) = h.reserve(0, q, bank, 16).unwrap();
        assert_eq!(first, reused);
        h.free(0, b).unwrap();
        h.free(0, c).unwrap();
        assert_eq!(h.reserve(0, q, bank, u32::MAX), Err(SsResult::Overflow));
    }
    #[test]
    fn domains_and_generations() {
        let q = Quota { first: 0, count: 1 };
        let mut threads = Slots::<u8, 2>::new(Domain::Thread);
        let t = threads.allocate(0, q, 42).unwrap();
        assert_eq!(threads.allocate(0, q, 1), Err(SsResult::Exhausted));
        assert_eq!(threads.get(1, t), Err(SsResult::Denied));
        threads.reclaim(0);
        let newer = threads.allocate(0, q, 10).unwrap();
        assert_ne!(t, newer);
        assert_eq!(threads.get(0, t), Err(SsResult::Stale));
        assert_eq!(threads.get(0, newer ^ (1 << 30)), Err(SsResult::Invalid));
        threads.free(0, newer).unwrap();
        threads.slots[0].generation = LAST_GENERATION;
        assert_eq!(threads.allocate(0, q, 10), Err(SsResult::Exhausted));
    }
    #[test]
    fn owner_errors_and_timer_commands_preserve_state() {
        let mut lock = Object::create(2, 0).unwrap();
        assert_eq!(lock.apply(NONE, 1, 0, 0), Err(SsResult::Context));
        assert_eq!(lock.apply(0, 0, 0, 0), Err(SsResult::Invalid));
        assert_eq!(lock.apply(0, 1, 0, 0), Ok(0));
        assert_eq!(lock.apply(0, 1, 0, 0), Err(SsResult::Deadlock));
        assert_eq!(lock.apply(1, 1, 0, 0), Err(SsResult::WouldBlock));
        for op in [2, 3] {
            assert_eq!(lock.apply(1, op, 0, 0), Err(SsResult::Denied));
            assert!(lock.busy());
        }
        assert_eq!(lock.apply(0, 2, 0, 0), Ok(0));
        assert!(!lock.busy());

        let mut timer = Object::create(4, 0).unwrap();
        assert_eq!(timer.apply(0, 1, 2, u32::MAX), Ok(0));
        assert_eq!(timer.apply(0, 4, 0, 0), Err(SsResult::Invalid));
        assert_eq!(timer.apply(0, 2, 0, 0), Ok(0));
        assert_eq!(timer.apply(0, 2, 0, 1), Ok(1));
        assert_eq!(timer.apply(0, 2, 0, 1), Ok(0));
        assert_eq!(timer.apply(0, 4, 1, 1), Ok(0));
        assert_eq!(timer.apply(0, 3, 0, 1), Ok(0));
        assert_eq!(timer.apply(0, 2, 0, 5), Ok(0));
    }

    #[test]
    fn object_quota_and_owner_cleanup() {
        let mut s = Slots::<Object, 1>::new(Domain::Object);
        let q = Quota { first: 0, count: 1 };
        let m = s.allocate(0, q, Object::create(2, 0).unwrap()).unwrap();
        s.get(0, m).unwrap().apply(5, 1, 0, 0).unwrap();
        assert_eq!(s.destroy(0, m), Err(SsResult::Busy));
        s.abandon(5);
        let lock = s.get(0, m).unwrap();
        assert_eq!(lock.apply(6, 1, 0, 0), Err(SsResult::OwnerDied));
        lock.apply(6, 3, 0, 0).unwrap();
        lock.apply(6, 2, 0, 0).unwrap();
        s.destroy(0, m).unwrap();
        let mut t = Object::create(4, 0).unwrap();
        t.apply(0, 4, 3, u32::MAX).unwrap();
        assert_eq!(t.apply(0, 2, 0, 8), Ok(3));
    }
}
