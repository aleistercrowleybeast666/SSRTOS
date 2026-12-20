//! SSJ1 measures dispatch-to-completion intervals for periodic jobs. All
//! timestamps are DWT values, not wall time. Only privileged code writes
//! these structures. No caller-provided address is accepted.
use crate::cycles::Status;
use core::sync::atomic::{compiler_fence, Ordering};

pub const CAPACITY: usize = 64;
const INVALID: u32 = 1;

#[derive(Clone, Copy, Default, PartialEq, Eq, Debug)]
#[repr(C)]
struct Row {
    thread: u32,
    tick_in: u32,
    tick_out: u32,
    start: u32,
    before_complete: u32,
    after_complete: u32,
    dispatches: u32,
    calls: u32,
    syscall_cycles: u32,
    max_syscall_cycles: u32,
    first_four: u32,
}

impl Row {
    const ZERO: Self = Self {
        thread: 0,
        tick_in: 0,
        tick_out: 0,
        start: 0,
        before_complete: 0,
        after_complete: 0,
        dispatches: 0,
        calls: 0,
        syscall_cycles: 0,
        max_syscall_cycles: 0,
        first_four: 0,
    };
}

pub struct Pending<const N: usize>([Row; N]);
impl<const N: usize> Pending<N> {
    pub const ZERO: Self = Self([Row::ZERO; N]);
}

#[repr(C)]
pub struct Log {
    meta: [u32; 6],
    count: u32,
    invalid: u32,
    rows: [Row; CAPACITY],
}

#[derive(Clone, Copy)]
pub struct Call {
    pub op: u32,
    pub before: u32,
    pub after: u32,
    pub tick: u32,
    pub ok: bool,
}

impl Log {
    pub const ZERO: Self = Self {
        meta: [0; 6],
        count: 0,
        invalid: 0,
        rows: [Row::ZERO; CAPACITY],
    };
    /// Called once, before the scheduler starts, with zero-initialized state.
    pub fn start(&mut self, status: Status, hz: u32, quantum: u32, threads: usize) {
        self.meta = [
            u32::from_le_bytes(*b"SSJ1"),
            1,
            status as u32,
            hz,
            quantum,
            threads as u32,
        ];
        if quantum == 0 || hz == 0 || !(1..=32).contains(&threads) {
            self.reject();
        }
    }

    pub fn active(&self) -> bool {
        self.meta[2] == Status::Counting as u32 && self.invalid == 0 && self.count < CAPACITY as u32
    }

    pub fn reject(&mut self) {
        if self.count < CAPACITY as u32 {
            self.invalid = INVALID;
        }
    }

    /// Keep the first dispatch through a preemption. Redispatches are
    /// explicit, so the reader can distinguish interrupted intervals.
    pub fn dispatch<const N: usize>(
        &mut self,
        slots: &mut Pending<N>,
        id: usize,
        tick: u32,
        stamp: u32,
    ) {
        if !self.active() {
            return;
        }
        if N != self.meta[5] as usize || id >= N {
            return self.reject();
        }
        let slot = &mut slots.0[id];
        if slot.dispatches == 0 {
            slot.thread = id as u32;
            slot.tick_in = tick;
            slot.start = stamp;
        }
        let Some(n) = slot.dispatches.checked_add(1) else {
            return self.reject();
        };
        slot.dispatches = n;
    }

    /// Record the successful service body and end the job only at SVC 64.
    /// Incomplete or ambiguous samples are never published as completions.
    pub fn syscall<const N: usize>(&mut self, slots: &mut Pending<N>, id: usize, call: Call) {
        if !self.active() {
            return;
        }
        if N != self.meta[5] as usize || id >= N || !call.ok {
            return self.reject();
        }
        let slot = &mut slots.0[id];
        let ticks = call.tick.wrapping_sub(slot.tick_in);
        let prior = call.before.wrapping_sub(slot.start);
        let duration = call.after.wrapping_sub(call.before);
        let elapsed = call.after.wrapping_sub(slot.start);
        if slot.dispatches == 0
            || duration == 0
            || elapsed > i32::MAX as u32
            || prior.checked_add(duration) != Some(elapsed)
            || ticks >= (i32::MAX as u32 / self.meta[4]).saturating_sub(1)
            || slot.syscall_cycles > prior
            || slot.calls == u32::MAX
        {
            return self.reject();
        }
        if slot.calls < 4 {
            slot.first_four |= call.op.min(255) << (8 * slot.calls);
        }
        slot.calls += 1;
        // prior + duration was checked and the total prior service time
        // cannot exceed prior, so this sum fits and remains within elapsed.
        slot.syscall_cycles += duration;
        slot.max_syscall_cycles = slot.max_syscall_cycles.max(duration);
        if call.op != 64 {
            return;
        }
        slot.before_complete = call.before;
        slot.after_complete = call.after;
        slot.tick_out = call.tick;
        self.rows[self.count as usize] = *slot;
        *slot = Row::ZERO;
        compiler_fence(Ordering::Release);
        self.count += 1;
    }
}

const _: () = assert!(core::mem::size_of::<Log>() == 2848);

#[cfg(test)]
mod tests {
    use super::*;

    fn log() -> Log {
        let mut log = Log::ZERO;
        log.start(Status::Counting, 16_000_000, 32_000, 2);
        log
    }
    fn svc(op: u32, start: u32, n: u32) -> Call {
        Call {
            op,
            before: start,
            after: start.wrapping_add(n),
            tick: 0,
            ok: true,
        }
    }

    #[test]
    fn first_dispatch_preemption_and_wrap_do_not_mix_jobs() {
        let mut a = log();
        let mut slots = Pending::<2>::ZERO;
        a.dispatch(&mut slots, 0, u32::MAX, u32::MAX - 30);
        a.syscall(&mut slots, 0, svc(65, u32::MAX - 25, 20));
        a.dispatch(&mut slots, 1, 0, 1);
        a.syscall(&mut slots, 1, svc(1, 5, 7));
        a.syscall(&mut slots, 1, svc(64, 22, 11));
        a.dispatch(&mut slots, 0, 0, 50);
        a.syscall(&mut slots, 0, svc(64, 60, 6));
        assert_eq!(a.count, 2);
        let one = a.rows[0];
        assert_eq!(
            (one.thread, one.dispatches, one.start, one.first_four),
            (1, 1, 1, 0x4001)
        );
        let zero = a.rows[1];
        assert_eq!(
            (zero.start, zero.dispatches, zero.calls),
            (u32::MAX - 30, 2, 2)
        );
        assert_eq!(
            (
                zero.syscall_cycles,
                zero.max_syscall_cycles,
                zero.first_four
            ),
            (26, 20, 0x4041)
        );
        assert_eq!(zero.after_complete.wrapping_sub(zero.start), 97);
        assert_eq!(zero.tick_out.wrapping_sub(zero.tick_in), 1);
        assert_eq!(slots.0, [Row::ZERO; 2]);
    }

    #[test]
    fn invalid_and_failed_calls_cannot_publish() {
        for bad in [
            svc(64, 0, 1),
            svc(64, 12, 0),
            svc(64, 12, 0x8000_0000),
            Call {
                ok: false,
                ..svc(64, 12, 25)
            },
            Call {
                tick: 70000,
                ..svc(64, 12, 25)
            },
        ] {
            let mut a = log();
            let mut slots = Pending::<2>::ZERO;
            a.dispatch(&mut slots, 0, 0, 10);
            a.syscall(&mut slots, 0, bad);
            assert!(!a.active());
            assert_eq!(a.count, 0);
            a.syscall(&mut slots, 0, svc(64, 15, 100));
            assert_eq!(a.count, 0);
        }
        let mut slots = Pending::<2>::ZERO;
        let mut a = log();
        a.syscall(&mut slots, 0, svc(64, 12, 100));
        assert_eq!(a.invalid, INVALID);
        let mut a = log();
        a.dispatch(&mut slots, 2, 0, 0);
        assert_eq!(a.invalid, INVALID);
        let mut a = log();
        let mut wrong = Pending::<1>::ZERO;
        a.dispatch(&mut wrong, 0, 0, 0);
        assert_eq!(a.invalid, INVALID);
        let mut a = Log::ZERO;
        a.start(Status::Missing, 16_000_000, 32_000, 2);
        assert!(!a.active());
    }

    #[test]
    fn fixed_capacity_and_first_four_service_codes() {
        let mut a = log();
        let mut slots = Pending::<2>::ZERO;
        for n in 0..CAPACITY {
            let id = n % 2;
            a.dispatch(&mut slots, id, 0, 10);
            for k in 1..=5 {
                a.syscall(&mut slots, id, svc(k, 10 + 10 * k, 5));
            }
            a.syscall(&mut slots, id, svc(64, 70, 5));
        }
        assert!(!a.active());
        assert_eq!(a.count, CAPACITY as u32);
        assert_eq!(a.rows[63].first_four, 0x04030201);
        assert_eq!(a.rows[63].calls, 6);
        a.reject();
        a.dispatch(&mut slots, 99, 0, 0);
        assert_eq!(a.invalid, 0);
    }
}
