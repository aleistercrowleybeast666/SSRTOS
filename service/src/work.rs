use ss_core::{Ss, SsResult, MAX_INTERVAL};
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Work {
    pub key: u32,
    pub releases: u32,
    pub events: u32,
}
/// Summary only. Private job keys and event masks stay in their owner's domain.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct WorkStatus {
    pub used: u32,
    pub ready: u32,
    pub periodic: u32,
    pub triggered: u32,
}
#[derive(Clone, Copy, Debug)]
struct Armed {
    key: u32,
    at: u64,
    period: u32,
    filter: u32,
    pending: u32,
}

/// One queue per application. Jobs with an event filter persist until
/// cancelled. Missed periodic releases coalesce and never phase-drift.
#[derive(Clone, Copy)]
pub struct WorkQueue<const N: usize> {
    jobs: [Option<Armed>; N],
    cursor: usize,
}
impl<const N: usize> Default for WorkQueue<N> {
    fn default() -> Self {
        Self::new()
    }
}
impl<const N: usize> WorkQueue<N> {
    pub const fn new() -> Self {
        Self {
            jobs: [None; N],
            cursor: 0,
        }
    }
    pub fn pending(&self) -> bool {
        self.jobs.iter().any(Option::is_some)
    }
    pub fn schedule(&mut self, now: u64, key: u32, delay: u32, period: u32, filter: u32) -> Ss {
        if period > MAX_INTERVAL
            || delay > MAX_INTERVAL
            || (filter != 0 && (delay != 0 || period != 0))
        {
            return Err(SsResult::Invalid);
        }
        if self.jobs.iter().flatten().any(|j| j.key == key) {
            return Err(SsResult::Busy);
        }
        let at = now
            .checked_add(u64::from(delay))
            .ok_or(SsResult::Overflow)?;
        let free = self
            .jobs
            .iter_mut()
            .find(|j| j.is_none())
            .ok_or(SsResult::Full)?;
        *free = Some(Armed {
            key,
            at,
            period,
            filter,
            pending: 0,
        });
        Ok(())
    }
    pub fn signal(&mut self, bits: u32) -> Ss {
        if bits == 0 {
            return Err(SsResult::Invalid);
        }
        for job in self.jobs.iter_mut().flatten() {
            job.pending |= job.filter & bits;
        }
        Ok(())
    }
    pub fn cancel(&mut self, key: u32) -> Ss {
        let slot = self
            .jobs
            .iter_mut()
            .find(|j| j.is_some_and(|x| x.key == key))
            .ok_or(SsResult::Empty)?;
        *slot = None;
        Ok(())
    }
    /// Inspect slots without consuming a release or moving the fairness cursor.
    pub fn status(&self, now: u64) -> WorkStatus {
        let mut view = WorkStatus::default();
        for job in self.jobs.iter().flatten() {
            let triggered = job.filter != 0;
            let ready = if triggered {
                job.pending != 0
            } else {
                now >= job.at
            };
            view.used += 1;
            view.ready += u32::from(ready);
            view.periodic += u32::from(job.period != 0);
            view.triggered += u32::from(triggered);
        }
        view
    }
    pub fn take(&mut self, now: u64) -> Ss<Work> {
        for offset in 0..N {
            let id = (self.cursor + offset) % N;
            let Some(job) = &mut self.jobs[id] else {
                continue;
            };
            let mut work = Work {
                key: job.key,
                releases: 1,
                events: job.pending,
            };
            if job.filter != 0 {
                if job.pending == 0 {
                    continue;
                }
                job.pending = 0;
            } else if now < job.at {
                continue;
            } else if job.period == 0 {
                self.jobs[id] = None;
            } else {
                let period = u64::from(job.period);
                let lag = now - job.at;
                let count = (lag / period).saturating_add(1);
                work.releases = u32::try_from(count).unwrap_or(u32::MAX);
                job.at = now
                    .checked_add(period - lag % period)
                    .ok_or(SsResult::Overflow)?;
            }
            self.cursor = (id + 1) % N;
            return Ok(work);
        }
        Err(SsResult::Empty)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn recovery_requires_no_delayed_jobs() {
        let mut q = WorkQueue::<1>::new();
        assert!(!q.pending());
        q.schedule(0, 1, 10, 0, 0).unwrap();
        assert!(q.pending());
        q.cancel(1).unwrap();
        assert!(!q.pending());
    }
    #[test]
    fn coalesce_periods_signals_and_honor_quota() {
        let mut q = WorkQueue::<3>::new();
        let now = u32::MAX as u64;
        q.schedule(now, 1, 0, 0, 0).unwrap();
        q.schedule(now, 2, 3, 4, 0).unwrap();
        q.schedule(now, 3, 0, 0, 5).unwrap();
        assert_eq!(q.schedule(now, 1, 0, 0, 0), Err(SsResult::Busy));
        assert_eq!(q.schedule(now, 4, 0, 0, 0), Err(SsResult::Full));
        assert_eq!(q.take(now).unwrap().key, 1);
        assert_eq!(q.take(now + 2), Err(SsResult::Empty));
        q.signal(3).unwrap();
        q.signal(4).unwrap();
        assert_eq!(
            q.take(now + 12).unwrap(),
            Work {
                key: 2,
                releases: 3,
                events: 0
            }
        );
        assert_eq!(q.take(now + 12).unwrap().events, 5);
        assert_eq!(q.take(now + 14), Err(SsResult::Empty));
        assert_eq!(q.take(now + 15).unwrap().releases, 1);
        q.cancel(2).unwrap();
        assert_eq!(q.cancel(2), Err(SsResult::Empty));
        assert_eq!(q.schedule(now, 2, 2, 0, 1), Err(SsResult::Invalid));
        assert_eq!(q.take(now + 100), Err(SsResult::Empty));
    }
    #[test]
    fn status_counts_slots_once_and_leaves_work_untouched() {
        let mut q = WorkQueue::<4>::new();
        let now = u64::from(u32::MAX);
        q.schedule(now, 1, 3, 0, 0).unwrap();
        q.schedule(now, 2, 1, 2, 0).unwrap();
        q.schedule(now, 3, 0, 0, 3).unwrap();
        let mut expected = WorkStatus {
            used: 3,
            ready: 0,
            periodic: 1,
            triggered: 1,
        };
        assert_eq!(q.status(now), expected);
        q.signal(7).unwrap();
        expected.ready = 2;
        assert_eq!(q.status(now + 1), expected);
        expected.ready = 3;
        assert_eq!(q.status(now + 7), expected);
        assert_eq!(q.take(now + 7).unwrap().key, 1);
        assert_eq!(q.take(now + 7).unwrap().releases, 4);
        assert_eq!(q.take(now + 7).unwrap().events, 3);
        expected.used = 2;
        expected.ready = 0;
        assert_eq!(q.status(now + 7), expected);
        q.cancel(2).unwrap();
        q.cancel(3).unwrap();
        assert_eq!(q.status(now + 9), WorkStatus::default());
    }
    #[test]
    fn rotating_cursor_prevents_permanently_ready_source_starvation() {
        let mut q = WorkQueue::<4>::new();
        for key in 0..4 {
            q.schedule(0, key, 0, 0, 1).unwrap();
        }
        let rounds = if cfg!(miri) { 512 } else { 20_000 };
        for n in 0..rounds {
            q.signal(1).unwrap();
            assert_eq!(q.take(n).unwrap().key, n as u32 % 4);
        }
    }
}
