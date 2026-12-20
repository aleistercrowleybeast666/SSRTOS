//! One regular single-shot ADC, no user memory, DMA, IRQ, or external trigger.
//! A detached conversion stays unavailable until its own EOC is consumed.
//! The old owner's sample is discarded, never reassigned to another caller.
use super::{authorize, Capability, Id, Operation, Request, Ss, SsResult, Tick, Timeout};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Sample {
    pub owner: Id,
    pub thread: u8,
    pub device: Id,
    pub channel: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Completion {
    Pending,
    Ready(u16),
    Overrun,
}

pub trait Converter {
    /// An error must leave no new conversion outstanding.
    fn begin(&mut self, channel: u32) -> Ss;
    /// Sample state once. Ready and Overrun consume the completed conversion.
    fn inspect(&mut self) -> Completion;
}

impl Sample {
    fn belongs_to(self, owner: Id, thread: Option<u8>) -> bool {
        self.owner == owner && thread.is_none_or(|id| self.thread == id)
    }

    fn authorize(self, grants: &[Capability]) -> Ss {
        authorize(
            grants,
            self.owner,
            Request {
                device: self.device,
                endpoint: self.channel,
                op: Operation::Adc,
                value: 0,
            },
        )
    }
}

enum State {
    Idle,
    Sampling(Sample, Timeout),
    Discarding,
}

pub struct Sampler<const THREADS: usize> {
    state: State,
    // A peer timing out later must not erase another thread's outcome.
    // No side table is allocated on targets without a staged ADC.
    expired: [Option<Sample>; THREADS],
    timeout: Tick,
}

impl<const THREADS: usize> Sampler<THREADS> {
    pub const fn new(timeout: Tick) -> Self {
        Self {
            state: State::Idle,
            expired: [None; THREADS],
            timeout,
        }
    }

    pub fn tick(&mut self, now: Tick) {
        if let State::Sampling(op, until) = self.state {
            if until.due(now) {
                // read() validates the thread index before starting hardware.
                self.expired[op.thread as usize] = Some(op);
                self.state = State::Discarding;
            }
        }
    }

    /// Calls are serialized by the same critical section as expiry and revoke.
    pub fn read(
        &mut self,
        converter: &mut impl Converter,
        grants: &[Capability],
        op: Sample,
        now: Tick,
    ) -> Ss<u32> {
        op.authorize(grants)?;
        self.tick(now);
        let receipt = self
            .expired
            .get_mut(op.thread as usize)
            .ok_or(SsResult::Invalid)?;
        if let Some(previous) = receipt {
            if *previous != op {
                return Err(SsResult::Busy);
            }
            *receipt = None;
            return Err(SsResult::Timeout);
        }
        match self.state {
            State::Sampling(current, _) if current != op => return Err(SsResult::Busy),
            State::Sampling(_, _) => return self.collect(converter),
            State::Discarding => {
                if converter.inspect() == Completion::Pending {
                    return Err(SsResult::Busy);
                }
                self.state = State::Idle;
            }
            State::Idle => {}
        }
        let until = Timeout::after(now, self.timeout)?;
        converter.begin(op.channel)?;
        self.state = State::Sampling(op, until);
        Err(SsResult::WouldBlock)
    }

    fn collect(&mut self, converter: &mut impl Converter) -> Ss<u32> {
        let result = match converter.inspect() {
            Completion::Pending => return Err(SsResult::WouldBlock),
            Completion::Overrun => Err(SsResult::Overflow),
            Completion::Ready(sample) => Ok(u32::from(sample)),
        };
        self.state = State::Idle;
        result
    }

    pub fn pending(&self, owner: Id, thread: Option<u8>) -> bool {
        matches!(self.state, State::Sampling(op, _) if op.belongs_to(owner, thread))
            || self
                .expired
                .iter()
                .flatten()
                .any(|op| op.belongs_to(owner, thread))
    }

    /// Keep the converter reserved for draining, but sever all application
    /// identity. This is only valid for a register-only, one-shot input.
    pub fn revoke(&mut self, owner: Id, thread: Option<u8>) {
        if matches!(self.state, State::Sampling(op, _) if op.belongs_to(owner, thread)) {
            self.state = State::Discarding;
        }
        for receipt in &mut self.expired {
            if receipt.is_some_and(|op| op.belongs_to(owner, thread)) {
                *receipt = None;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::READ;

    const OP: Sample = Sample {
        owner: 1,
        thread: 2,
        device: 0,
        channel: 1,
    };
    const GRANT: Capability = Capability {
        owner: 1,
        device: 0,
        first: 1,
        last: 2,
        rights: READ,
        exclusive: false,
    };

    struct Source {
        result: Completion,
        starts: u8,
        probes: u8,
    }
    impl Converter for Source {
        fn begin(&mut self, _: u32) -> Ss {
            self.starts += 1;
            Ok(())
        }
        fn inspect(&mut self) -> Completion {
            self.probes += 1;
            core::mem::replace(&mut self.result, Completion::Pending)
        }
    }

    fn state() -> (Sampler<4>, Source) {
        (
            Sampler::new(3),
            Source {
                result: Completion::Pending,
                starts: 0,
                probes: 0,
            },
        )
    }

    #[test]
    fn only_the_issuer_collects_the_requested_channel() {
        let (mut s, mut c) = state();
        let read = |s: &mut Sampler<4>, c: &mut Source, op| s.read(c, &[GRANT], op, 12);
        assert_eq!(read(&mut s, &mut c, OP), Err(SsResult::WouldBlock));
        c.result = Completion::Ready(0x321);
        for op in [
            Sample { channel: 3, ..OP },
            Sample { owner: 3, ..OP },
            Sample { device: 1, ..OP },
        ] {
            assert_eq!(read(&mut s, &mut c, op), Err(SsResult::Denied));
        }
        for op in [Sample { channel: 2, ..OP }, Sample { thread: 1, ..OP }] {
            assert_eq!(read(&mut s, &mut c, op), Err(SsResult::Busy));
        }
        assert_eq!((c.starts, c.probes), (1, 0));
        assert_eq!(read(&mut s, &mut c, OP), Ok(0x321));
        assert!(!s.pending(1, None));
        assert_eq!(read(&mut s, &mut c, OP), Err(SsResult::WouldBlock));
        c.result = Completion::Overrun;
        assert_eq!(read(&mut s, &mut c, OP), Err(SsResult::Overflow));
        assert!(!s.pending(1, None));
    }

    #[test]
    fn timeout_and_early_exit_cannot_relabel_a_late_value() {
        for stop in [true, false] {
            let (mut s, mut c) = state();
            let peer = Sample {
                owner: 2,
                thread: 3,
                channel: 2,
                ..OP
            };
            let grants = [GRANT, Capability { owner: 2, ..GRANT }];
            assert_eq!(
                s.read(&mut c, &grants, OP, u32::MAX - 1),
                Err(SsResult::WouldBlock)
            );
            s.revoke(1, Some(3));
            assert!(s.pending(1, None));
            assert_eq!(s.read(&mut c, &grants, OP, 0), Err(SsResult::WouldBlock));
            if stop {
                s.revoke(1, Some(2));
            } else {
                s.tick(1);
                assert!(s.pending(1, None));
                assert_eq!(s.read(&mut c, &grants, OP, 1), Err(SsResult::Timeout));
            }
            assert!(!s.pending(1, None));
            for t in 1..=10 {
                assert_eq!(s.read(&mut c, &grants, peer, t), Err(SsResult::Busy));
            }
            assert_eq!(c.starts, 1);
            c.result = Completion::Ready(999);
            assert_eq!(s.read(&mut c, &grants, peer, 11), Err(SsResult::WouldBlock));
            assert_eq!(s.read(&mut c, &grants, peer, 12), Err(SsResult::WouldBlock));
            c.result = Completion::Ready(123);
            assert_eq!(s.read(&mut c, &grants, peer, 13), Ok(123));
            assert_eq!(c.starts, 2);
        }
    }

    #[test]
    fn one_timeout_receipt_per_thread_survives_a_peers_timeout() {
        let (mut s, mut c) = state();
        let grants = [GRANT, Capability { owner: 3, ..GRANT }];
        let peer = Sample {
            owner: 3,
            thread: 3,
            ..OP
        };
        let bogus = Sample { thread: 4, ..OP };
        assert_eq!(s.read(&mut c, &grants, bogus, 0), Err(SsResult::Invalid));
        assert_eq!(c.starts, 0);
        assert_eq!(s.read(&mut c, &grants, OP, 0), Err(SsResult::WouldBlock));
        c.result = Completion::Ready(1234);
        assert_eq!(s.read(&mut c, &grants, peer, 3), Err(SsResult::WouldBlock));
        s.tick(6);
        assert!(s.pending(1, Some(2)) && s.pending(3, Some(3)));
        assert_eq!(
            s.read(&mut c, &grants, Sample { channel: 2, ..OP }, 6),
            Err(SsResult::Busy)
        );
        assert_eq!(s.read(&mut c, &grants, OP, 6), Err(SsResult::Timeout));
        assert_eq!(s.read(&mut c, &grants, peer, 6), Err(SsResult::Timeout));
        assert!(!s.pending(1, None) && !s.pending(3, None));
        assert_eq!(c.starts, 2);
    }

    #[test]
    fn timeout_is_application_local_and_cleared_on_restart() {
        let (mut s, mut c) = state();
        let grants = [GRANT, Capability { owner: 3, ..GRANT }];
        let other = Sample {
            owner: 3,
            thread: 3,
            ..OP
        };
        assert_eq!(s.read(&mut c, &grants, OP, 0), Err(SsResult::WouldBlock));
        c.result = Completion::Overrun;
        assert_eq!(s.read(&mut c, &grants, other, 3), Err(SsResult::WouldBlock));
        s.revoke(1, None);
        assert!(!s.pending(1, None));
        assert!(s.pending(3, None));
        assert_eq!(s.read(&mut c, &grants, OP, 4), Err(SsResult::Busy));
        c.result = Completion::Ready(3);
        assert_eq!(s.read(&mut c, &grants, other, 4), Ok(3));
    }
}
