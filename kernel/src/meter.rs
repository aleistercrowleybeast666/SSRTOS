//! Fine-grained debit for a fixed, free-running platform counter. The port
//! owns dispatch intervals. The wall clock advances independently via tick().
//! One meter must stay paired with its schedule over the whole boot.
use super::{Account, Events, Schedule};
use ss_core::{Ss, SsResult, MAX_INTERVAL};

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct Counter {
    /// Lifetime observed service in timer counts, including overshoot.
    pub counts: u64,
    /// Already consumed part of the next tick, reset only at replenishment.
    pub partial: u32,
    /// Maximum observed debit beyond the grant in a single interval.
    pub peak_excess: u32,
    pub intervals: u32,
}

impl Counter {
    const EMPTY: Self = Self {
        counts: 0,
        partial: 0,
        peak_excess: 0,
        intervals: 0,
    };

    fn allowance(&self, account: &Account, unit: u32) -> u32 {
        if account.left == 0 {
            return MAX_INTERVAL;
        }
        let total = u64::from(account.remaining) * u64::from(unit);
        total
            .saturating_sub(u64::from(self.partial))
            .min(u64::from(MAX_INTERVAL)) as u32
    }

    fn debit(&mut self, account: &mut Account, elapsed: u32, unit: u32, grant: u32) -> bool {
        self.counts = self.counts.saturating_add(u64::from(elapsed));
        self.intervals = self.intervals.saturating_add(1);
        self.peak_excess = self.peak_excess.max(elapsed.saturating_sub(grant));
        // Both operands are bounded. There is no 64 bit division in the ISR.
        let sum = self.partial + elapsed;
        self.partial = sum % unit;
        account.charge(sum / unit)
    }
}

/// A wrap is valid when successive timestamps are at most half a counter
/// range apart. This test cannot detect an entire unobserved counter turn.
pub fn elapsed(start: u32, end: u32) -> Ss<u32> {
    let dt = end.wrapping_sub(start);
    if dt > MAX_INTERVAL {
        Err(SsResult::Overflow)
    } else {
        Ok(dt)
    }
}

pub struct Meter<const N: usize, const A: usize> {
    unit: u32,
    threads: [Counter; N],
    apps: [Counter; A],
}

impl<const N: usize, const A: usize> Meter<N, A> {
    pub const fn new(unit: u32) -> Self {
        assert!(unit > 0 && unit <= 0x0100_0000);
        Self {
            unit,
            threads: [Counter::EMPTY; N],
            apps: [Counter::EMPTY; A],
        }
    }

    pub fn thread(&self, id: usize) -> Ss<Counter> {
        self.threads.get(id).copied().ok_or(SsResult::Invalid)
    }

    pub fn app(&self, id: usize) -> Ss<Counter> {
        self.apps.get(id).copied().ok_or(SsResult::Invalid)
    }

    fn allowances<const W: usize>(
        &self,
        s: &Schedule<N, A, W>,
        id: usize,
    ) -> Ss<(usize, u32, u32)> {
        let app = s.jobs.get(id).ok_or(SsResult::Invalid)?.app as usize;
        let thread = self.threads[id].allowance(&s.accounts[id], self.unit);
        let total = self.apps[app].allowance(&s.totals[app], self.unit);
        Ok((app, thread, total))
    }

    /// Hardware compare deadline relative to the timestamp at dispatch.
    /// The caller selects only an eligible, active thread.
    pub fn grant<const W: usize>(&self, s: &Schedule<N, A, W>, id: usize) -> Ss<u32> {
        let (_, thread, app) = self.allowances(s, id)?;
        Ok(thread.min(app))
    }

    /// An exit or a completion SVC may already have withdrawn eligibility.
    /// Debit the owner selected at dispatch, never the next ready thread.
    pub fn charge<const W: usize>(
        &mut self,
        s: &mut Schedule<N, A, W>,
        id: usize,
        dt: u32,
    ) -> Ss<Events> {
        if dt > MAX_INTERVAL {
            return Err(SsResult::Overflow);
        }
        let (app, thread_grant, app_grant) = self.allowances(s, id)?;
        if thread_grant == 0 || app_grant == 0 {
            return Err(SsResult::State);
        }
        Ok(Events {
            thread_exhausted: self.threads[id].debit(
                &mut s.accounts[id],
                dt,
                self.unit,
                thread_grant,
            ),
            app_exhausted: self.apps[app].debit(&mut s.totals[app], dt, self.unit, app_grant),
            ..Events::default()
        })
    }

    /// End the active interval before calling. Refill each account according
    /// to its own countdown, independent of activation or application restart.
    pub fn tick<const W: usize>(&mut self, s: &mut Schedule<N, A, W>) -> Events {
        // Keep both loops bounded by the configured arrays. A chain of
        // zipped iterators is expensive on the unoptimized exception path.
        let mut i = 0;
        while i < N {
            if s.accounts[i].left == 1 {
                self.threads[i].partial = 0;
            }
            i += 1;
        }
        i = 0;
        while i < A {
            if s.totals[i].left == 1 {
                self.apps[i].partial = 0;
            }
            i += 1;
        }
        s.apply(None, 1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::time::{Job, Limit, Window};
    const L: Limit = Limit {
        budget: 2,
        replenish: 3,
    };
    const JOB: Job = Job {
        app: 0,
        limit: L,
        period: 3,
        deadline: 3,
    };
    static JOBS: [Job; 2] = [JOB, JOB];
    static APPS: [Limit; 1] = [Limit {
        budget: 3,
        replenish: 5,
    }];
    static WINDOWS: [Window; 1] = [Window {
        app: 0,
        start: 0,
        length: 5,
    }];

    fn pair() -> (Schedule<2, 1, 1>, Meter<2, 1>) {
        let mut s = Schedule::new(&JOBS, &APPS, &WINDOWS, 5);
        for i in 0..2 {
            s.activate(i).unwrap();
        }
        (s, Meter::new(100))
    }

    #[test]
    fn rapid_switches_cannot_create_or_duplicate_supply() {
        let (mut s, mut m) = pair();
        for n in 0..300 {
            let id = n % 2;
            let e = m.charge(&mut s, id, 1).unwrap();
            assert_eq!(e.app_exhausted, n == 299);
            assert!(!e.thread_exhausted);
            assert_eq!(m.app(0).unwrap().counts, n as u64 + 1);
        }
        assert_eq!(m.thread(1).unwrap().partial, 50);
        assert_eq!(m.grant(&s, 0), Ok(0));
        assert_eq!(s.eligible(), 0);
        assert_eq!(m.charge(&mut s, 0, 1), Err(SsResult::State));
        assert_eq!(s.total(0).unwrap().exhaustions(), 1);
        for _ in 0..3 {
            m.tick(&mut s);
        }
        assert_eq!(m.thread(0).unwrap().partial, 0);
        assert_eq!(s.eligible(), 0);
        for _ in 0..2 {
            m.tick(&mut s);
        }
        assert_eq!(s.eligible(), 3);
        assert_eq!(m.grant(&s, 1), Ok(200));
        assert_eq!(m.app(0).unwrap().counts, 300);
    }

    #[test]
    fn late_charge_on_block_or_restart_still_belongs_to_outgoing_owner() {
        let (mut s, mut m) = pair();
        s.complete(0).unwrap();
        m.charge(&mut s, 0, 87).unwrap();
        s.deactivate(0).unwrap();
        s.activate(0).unwrap();
        assert_eq!(m.grant(&s, 0), Ok(113));
        let e = m.charge(&mut s, 0, 121).unwrap();
        assert!(e.thread_exhausted && !e.app_exhausted);
        assert_eq!(m.thread(0).unwrap().peak_excess, 8);
        assert_eq!(m.grant(&s, 1), Ok(92));
        assert!(m.charge(&mut s, 1, 99).unwrap().app_exhausted);
        assert_eq!(m.app(0).unwrap().peak_excess, 7);
        assert_eq!(s.total(0).unwrap().exhaustions(), 1);
    }

    #[test]
    fn wrap_and_invalid_interval_leave_accounting_atomic() {
        assert_eq!(elapsed(u32::MAX - 6, 5), Ok(12));
        assert_eq!(elapsed(1, 0), Err(SsResult::Overflow));
        let (mut s, mut m) = pair();
        assert_eq!(m.charge(&mut s, 2, 1), Err(SsResult::Invalid));
        assert_eq!(m.charge(&mut s, 0, 0x8000_0000), Err(SsResult::Overflow));
        assert_eq!(m.app(0).unwrap(), Counter::EMPTY);
        let e = m.charge(&mut s, 0, MAX_INTERVAL).unwrap();
        assert!(e.thread_exhausted && e.app_exhausted);
        assert_eq!(m.app(0).unwrap().peak_excess, MAX_INTERVAL - 300);
    }
}
