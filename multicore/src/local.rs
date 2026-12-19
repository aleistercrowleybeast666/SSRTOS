//! Static partition model. The same IDs refer to the same apps and threads
//! in all images. A local ready set can only contain bits assigned at boot.
use ss_core::{Ss, SsResult, Tick};
use ss_kernel::{
    time::{Events, Job, Schedule},
    CoreState, Notification, Timer, NOTIFY_KEY,
};

#[derive(Clone, Copy, Debug)]
pub struct Binding {
    pub job: Job,
    pub priority: u8,
    pub threshold: u8,
}

pub struct Partition<const C: usize, const A: usize, const N: usize> {
    owners: [u8; A],
    bindings: [Binding; N],
    masks: [u32; C],
}
impl<const C: usize, const A: usize, const N: usize> Partition<C, A, N> {
    pub const fn new(owners: [u8; A], bindings: [Binding; N]) -> Ss<Self> {
        if C == 0 || C > 32 || N == 0 || N > 32 || A == 0 || A > 32 {
            return Err(SsResult::Invalid);
        }
        let mut masks = [0; C];
        let mut i = 0;
        while i < A {
            if owners[i] as usize >= C {
                return Err(SsResult::Invalid);
            }
            i += 1;
        }
        let mut i = 0;
        let mut seen = 0u32;
        while i < N {
            let b = bindings[i];
            let a = b.job.app as usize;
            if a >= A || b.priority >= 32 || b.threshold > b.priority {
                return Err(SsResult::Invalid);
            }
            masks[owners[a] as usize] |= 1 << i;
            seen |= 1 << a;
            i += 1;
        }
        if seen != u32::MAX >> (32 - A) {
            return Err(SsResult::Invalid);
        }
        Ok(Self {
            owners,
            bindings,
            masks,
        })
    }
    pub const fn jobs(&self) -> [Job; N] {
        let mut result = [self.bindings[0].job; N];
        let mut i = 0;
        while i < N {
            result[i] = self.bindings[i].job;
            i += 1;
        }
        result
    }
    pub fn owner(&self, app: u8) -> Ss<u8> {
        self.owners
            .get(app as usize)
            .copied()
            .ok_or(SsResult::Invalid)
    }
    pub fn mask(&self, cpu: u8) -> Ss<u32> {
        self.masks
            .get(cpu as usize)
            .copied()
            .ok_or(SsResult::Invalid)
    }

    /// Schedule input arrays are generated constants, checked by Schedule::new.
    /// The board supplies one native trap/kernel stack per CPU.
    pub fn local<const W: usize>(
        &self,
        cpu: u8,
        now: Tick,
        quantum: Tick,
        budgets: Schedule<N, A, W>,
    ) -> Ss<Local<N, A, W>> {
        self.with_storage(cpu, now, quantum, budgets, u32::MAX)
    }
    /// S and T size optional notification and software timer storage.
    pub fn with_storage<const W: usize, const S: usize, const T: usize>(
        &self,
        cpu: u8,
        now: Tick,
        quantum: Tick,
        budgets: Schedule<N, A, W>,
        enabled: u32,
    ) -> Ss<Local<N, A, W, S, T>> {
        let mask = self.mask(cpu)?;
        let enabled = enabled & mask;
        if S < enabled.count_ones() as usize
            || (T != 0 && T != N)
            || quantum > ss_core::MAX_INTERVAL
        {
            return Err(SsResult::Invalid);
        }
        if budgets
            .windows()
            .iter()
            .any(|w| self.owners[w.app as usize] != cpu)
        {
            return Err(SsResult::Denied);
        }
        let mut unit = Local {
            cpu,
            mask,
            core: CoreState::new(now, quantum),
            budgets,
            enabled,
            timers: [Timer::default(); T],
            signals: [const { Notification::new() }; S],
        };
        for (i, b) in self.bindings.iter().enumerate() {
            if unit.budgets.job(i)? != b.job {
                return Err(SsResult::Invalid);
            }
            if mask & (1 << i) != 0 {
                unit.core
                    .start(i as u8, b.job.app, b.priority, b.threshold)?;
                unit.budgets.activate(i)?;
            } else {
                unit.budgets.deactivate(i)?;
            }
        }
        unit.schedule();
        Ok(unit)
    }
}

pub struct Local<
    const N: usize,
    const A: usize,
    const W: usize,
    const S: usize = N,
    const T: usize = N,
> {
    cpu: u8,
    mask: u32,
    core: CoreState<N>,
    budgets: Schedule<N, A, W>,
    enabled: u32,
    timers: [Timer; T],
    signals: [Notification; S],
}
impl<const N: usize, const A: usize, const W: usize, const S: usize, const T: usize>
    Local<N, A, W, S, T>
{
    pub fn cpu(&self) -> u8 {
        self.cpu
    }
    pub fn scheduler(&self) -> &CoreState<N> {
        &self.core
    }
    pub fn budgets(&self) -> &Schedule<N, A, W> {
        &self.budgets
    }
    fn owned(&self, id: u8) -> Ss<usize> {
        if id as usize >= N {
            return Err(SsResult::Invalid);
        }
        if self.mask & (1 << id) == 0 {
            return Err(SsResult::Denied);
        }
        Ok(id as usize)
    }
    fn slot(&self, id: u8) -> Ss<usize> {
        self.owned(id)?;
        let bit = 1u32 << id;
        if self.enabled & bit == 0 {
            return Err(SsResult::Unsupported);
        }
        Ok((self.enabled & (bit - 1)).count_ones() as usize)
    }
    pub fn schedule(&mut self) -> Option<u8> {
        self.core
            .select_allowed(self.mask & self.budgets.eligible())
    }
    pub fn arm(&mut self, id: u8, delay: Tick, period: Tick) -> Ss {
        let index = self.owned(id)?;
        self.timers
            .get_mut(index)
            .ok_or(SsResult::Unsupported)?
            .arm(self.core.now(), delay, period)
    }
    pub fn poll(&mut self, id: u8) -> Ss<u32> {
        let index = self.owned(id)?;
        Ok(self
            .timers
            .get_mut(index)
            .ok_or(SsResult::Unsupported)?
            .poll(self.core.now()))
    }
    pub fn notify(&mut self, id: u8, bits: u32) -> Ss {
        let index = self.slot(id)?;
        self.signals[index].send(&mut self.core, id, bits)?;
        self.schedule();
        Ok(())
    }
    pub fn wait(&mut self, ticks: Tick) -> Ss<Option<u32>> {
        let id = self.core.current().ok_or(SsResult::Context)?;
        let slot = self.slot(id)?;
        if self.signals[slot].pending() {
            return self.signals[slot].take().map(Some);
        }
        if ticks == 0 {
            return Err(SsResult::Empty);
        }
        self.core.wait(id, NOTIFY_KEY, ticks)?;
        self.schedule();
        Ok(None)
    }
    pub fn sleep(&mut self, ticks: Tick) -> Ss {
        self.core.sleep(ticks)?;
        self.schedule();
        Ok(())
    }
    pub fn block(&mut self, key: u16, ticks: Tick) -> Ss {
        let id = self.core.current().ok_or(SsResult::Context)?;
        self.core.wait(id, key, ticks)?;
        self.schedule();
        Ok(())
    }
    pub fn wake_one(&mut self, key: u16) -> Option<u8> {
        let id = self.core.signal(key)?;
        self.schedule();
        Some(id)
    }
    pub fn pending(&self, id: u8) -> Ss<bool> {
        let i = self.slot(id)?;
        Ok(self.signals[i].pending())
    }
    pub fn take(&mut self, id: u8) -> Ss<u32> {
        let i = self.slot(id)?;
        self.signals[i].take()
    }
    pub fn exit(&mut self) -> Ss {
        let id = self.core.current().ok_or(SsResult::Context)?;
        self.core.remove(id)?;
        self.budgets.deactivate(id as usize)?;
        self.schedule();
        Ok(())
    }
    pub fn tick(&mut self) -> Ss<Events> {
        let events = self
            .budgets
            .advance(self.core.current().map(usize::from), 1)?;
        self.core.advance(1)?;
        self.schedule();
        Ok(events)
    }
    pub fn yield_current(&mut self) -> Option<u8> {
        self.core.yield_current();
        self.schedule()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ss_kernel::{
        time::{Limit, Window},
        State,
    };
    const L: Limit = Limit {
        budget: 2,
        replenish: 5,
    };
    const fn task(app: u8, priority: u8) -> Binding {
        Binding {
            job: Job {
                app,
                limit: Limit::OFF,
                period: 0,
                deadline: 0,
            },
            priority,
            threshold: priority,
        }
    }
    const MAP: Partition<2, 3, 4> = match Partition::new(
        [0, 1, 0],
        [task(0, 4), task(1, 1), task(2, 12), task(1, 15)],
    ) {
        Ok(v) => v,
        Err(_) => panic!("invalid static topology"),
    };
    static JOBS: [Job; 4] = MAP.jobs();
    static BUDGETS: [Limit; 3] = [L, Limit::OFF, Limit::OFF];
    fn clock() -> Schedule<4, 3, 0> {
        Schedule::new(&JOBS, &BUDGETS, &[], 0)
    }
    #[test]
    fn masks_local_notification_and_phase_are_independent() {
        let mut a = MAP.local(0, u32::MAX - 1, 1, clock()).unwrap();
        let mut b = MAP.local(1, 10, 1, clock()).unwrap();
        assert_eq!(MAP.mask(0), Ok(5));
        assert_eq!(MAP.mask(1), Ok(10));
        assert_eq!(a.scheduler().current(), Some(0));
        assert_eq!(b.scheduler().current(), Some(1));
        assert_eq!(b.scheduler().thread(0).unwrap().state(), State::Dormant);
        assert_eq!(b.notify(0, 1), Err(SsResult::Denied));
        assert_eq!(b.arm(2, 3, 1), Err(SsResult::Denied));
        assert_eq!(b.wait(8), Ok(None));
        assert_eq!(b.scheduler().current(), Some(3));
        a.arm(2, 2, 2).unwrap();
        a.tick().unwrap();
        assert!(a.tick().unwrap().app_exhausted);
        assert_eq!(a.poll(2), Ok(1));
        assert_eq!(a.scheduler().current(), Some(2));
        assert_eq!(b.scheduler().now(), 10);
        b.notify(1, 8).unwrap();
        assert_eq!(b.scheduler().current(), Some(1));
        assert_eq!(b.wait(0), Ok(Some(8)));
        assert_eq!(a.budgets().total(0).unwrap().used(), 2);
        assert_eq!(b.budgets().total(0).unwrap().used(), 0);
        for _ in 0..3 {
            a.tick().unwrap();
        }
        assert_eq!(a.scheduler().current(), Some(0));
        assert_eq!(a.scheduler().now(), 3);
        assert!(a.scheduler().consistent() && b.scheduler().consistent());
    }
    #[test]
    fn absent_notification_and_timer_slots_consume_no_array_storage() {
        let mut x: Local<4, 3, 0, 0, 0> = MAP.with_storage(0, 0, 0, clock(), 0).unwrap();
        assert_eq!(x.notify(0, 1), Err(SsResult::Unsupported));
        assert_eq!(x.wait(1), Err(SsResult::Unsupported));
        assert_eq!(x.arm(0, 1, 1), Err(SsResult::Unsupported));
        assert!(MAP.with_storage::<0, 0, 0>(0, 0, 0, clock(), 1).is_err());
        assert!(core::mem::size_of_val(&x) < core::mem::size_of::<Local<4, 3, 0>>());
        let mut one: Local<4, 3, 0, 1, 0> = MAP.with_storage(0, 0, 0, clock(), 4).unwrap();
        one.notify(2, 3).unwrap();
        assert_eq!(one.take(2), Ok(3));
        assert_eq!(one.take(0), Err(SsResult::Unsupported));
    }
    #[test]
    fn malformed_and_inconsistent_static_assignments_are_rejected() {
        assert!(Partition::<2, 1, 1>::new([2], [task(0, 0)]).is_err());
        assert!(Partition::<2, 2, 1>::new([0, 1], [task(0, 0)]).is_err());
        assert!(Partition::<2, 1, 1>::new([0], [task(1, 0)]).is_err());
        assert!(MAP.local(2, 0, 0, clock()).is_err());
        static BAD: [Job; 4] = [task(1, 1).job; 4];
        let bad = Schedule::new(&BAD, &BUDGETS, &[], 0);
        assert!(MAP.local(0, 0, 0, bad).is_err());
        let wrong = Schedule::new(
            &JOBS,
            &BUDGETS,
            &[Window {
                app: 1,
                start: 1,
                length: 2,
            }],
            5,
        );
        assert!(MAP.local(0, 0, 0, wrong).is_err());
    }
    #[test]
    fn parallel_windows_do_not_consume_another_cores_slots() {
        let s0 = Schedule::new(
            &JOBS,
            &BUDGETS,
            &[Window {
                app: 2,
                start: 0,
                length: 1,
            }],
            3,
        );
        let s1 = Schedule::new(
            &JOBS,
            &BUDGETS,
            &[Window {
                app: 1,
                start: 0,
                length: 2,
            }],
            3,
        );
        let mut a = MAP.local(0, 0, 0, s0).unwrap();
        let mut b = MAP.local(1, 0, 0, s1).unwrap();
        let frames = if cfg!(miri) { 160 } else { 10_000 };
        for i in 0..frames * 3 {
            assert_eq!(a.scheduler().current(), (i % 3 == 0).then_some(2));
            assert_eq!(b.scheduler().current(), (i % 3 != 2).then_some(1));
            a.tick().unwrap();
            b.tick().unwrap();
        }
        assert_eq!(a.budgets().total(2).unwrap().used(), frames);
        assert_eq!(b.budgets().total(1).unwrap().used(), frames * 2);
    }
}
