//! Fixed-window supply, periodic budgets and job deadlines. Time in kernel
//! ticks. A charge describes the interval ending at the new timestamp.
use ss_core::{Ss, SsResult, Tick, MAX_INTERVAL};
#[path = "meter.rs"]
pub mod meter;
#[path = "wall.rs"]
pub mod wall;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum Policy {
    Resume,
    RestartJob,
    RestartApp,
    StopApp,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[repr(C)]
pub struct Limit {
    pub budget: Tick,
    pub replenish: Tick,
}
impl Limit {
    pub const OFF: Self = Self {
        budget: 0,
        replenish: 0,
    };
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[repr(C)]
pub struct Job {
    pub app: u8,
    pub limit: Limit,
    pub period: Tick,
    pub deadline: Tick,
}
#[derive(Clone, Copy, Debug)]
#[repr(C)]
pub struct Window {
    pub app: u8,
    pub start: Tick,
    pub length: Tick,
}
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Events {
    pub thread_exhausted: bool,
    pub app_exhausted: bool,
    pub deadlines: u32,
    pub releases: u32,
}
#[derive(Clone, Copy, Debug)]
pub struct Account {
    remaining: Tick,
    left: Tick,
    used: u64,
    exhaustions: u32,
}
impl Account {
    const fn new(l: Limit) -> Self {
        assert!(
            l.budget <= l.replenish
                && (l.budget == 0) == (l.replenish == 0)
                && l.replenish <= MAX_INTERVAL
        );
        Self {
            remaining: l.budget,
            left: l.replenish,
            used: 0,
            exhaustions: 0,
        }
    }
    pub fn remaining(&self) -> Tick {
        if self.left == 0 {
            u32::MAX
        } else {
            self.remaining
        }
    }
    pub fn used(&self) -> u64 {
        self.used
    }
    pub fn exhaustions(&self) -> u32 {
        self.exhaustions
    }
    fn charge(&mut self, elapsed: Tick) -> bool {
        self.used = self.used.saturating_add(u64::from(elapsed));
        if self.left == 0 || self.remaining == 0 {
            return false;
        }
        self.remaining = self.remaining.saturating_sub(elapsed);
        if self.remaining == 0 {
            self.exhaustions = self.exhaustions.saturating_add(1);
            return true;
        }
        false
    }
    fn advance(&mut self, l: Limit, dt: Tick) {
        if self.left == 0 {
            return;
        }
        if dt < self.left {
            self.left -= dt;
            return;
        }
        // All callers stop on or before the first replenishment.
        // No target formats or prints these operands. Preserve the equality
        // check without pulling numeric Debug formatting into the handler.
        debug_assert!(dt == self.left);
        self.left = l.replenish;
        self.remaining = l.budget;
    }
}
#[derive(Clone, Copy, Debug)]
struct Release {
    until: Tick,
    due: Tick,
    complete: bool,
    misses: u32,
}
impl Release {
    const fn new(j: Job) -> Self {
        Self {
            until: j.period,
            due: j.deadline,
            complete: false,
            misses: 0,
        }
    }
}
/// Avoid absolute comparisons across counter wrap. All phase counters are
/// bounded countdowns. Active slices must stop at the next policy event.
pub struct Schedule<const N: usize, const A: usize, const W: usize> {
    jobs: &'static [Job; N],
    apps: &'static [Limit; A],
    windows: &'static [Window; W],
    frame: Tick,
    phase: Tick,
    // First window whose exclusive end is strictly after phase, or W.
    window_index: u8,
    accounts: [Account; N],
    totals: [Account; A],
    releases: [Release; N],
    active: u32,
}
impl<const N: usize, const A: usize, const W: usize> Schedule<N, A, W> {
    pub const fn new(
        jobs: &'static [Job; N],
        apps: &'static [Limit; A],
        windows: &'static [Window; W],
        frame: Tick,
    ) -> Self {
        assert!(
            N <= 32 && A <= 32 && W <= 128 && (W == 0) == (frame == 0) && frame <= MAX_INTERVAL
        );
        let mut accounts = [Account::new(Limit::OFF); N];
        let mut totals = [Account::new(Limit::OFF); A];
        let mut releases = [Release {
            until: 0,
            due: 0,
            complete: false,
            misses: 0,
        }; N];
        let mut i = 0;
        while i < N {
            let j = jobs[i];
            assert!((j.app as usize) < A && j.period <= MAX_INTERVAL && j.deadline <= MAX_INTERVAL);
            assert!(j.period == 0 || j.deadline <= j.period);
            accounts[i] = Account::new(j.limit);
            releases[i] = Release::new(j);
            i += 1;
        }
        i = 0;
        while i < A {
            totals[i] = Account::new(apps[i]);
            i += 1;
        }
        i = 0;
        let mut prev = 0;
        while i < W {
            let w = windows[i];
            assert!(
                (w.app as usize) < A
                    && w.length > 0
                    && w.start >= prev
                    && w.start < frame
                    && w.length <= frame - w.start
            );
            prev = w.start + w.length;
            i += 1;
        }
        Self {
            jobs,
            apps,
            windows,
            frame,
            phase: 0,
            window_index: 0,
            accounts,
            totals,
            releases,
            active: 0,
        }
    }
    pub fn activate(&mut self, id: usize) -> Ss {
        let j = *self.jobs.get(id).ok_or(SsResult::Invalid)?;
        let missed = self.releases[id].misses;
        self.releases[id] = Release::new(j);
        self.releases[id].misses = missed;
        self.active |= 1 << id;
        // Activation does not refill a budget. Restarts cannot mint CPU time.
        Ok(())
    }
    pub fn deactivate(&mut self, id: usize) -> Ss {
        if id >= N {
            return Err(SsResult::Invalid);
        }
        self.active &= !(1 << id);
        Ok(())
    }
    pub fn job(&self, id: usize) -> Ss<Job> {
        self.jobs.get(id).copied().ok_or(SsResult::Invalid)
    }
    pub fn windows(&self) -> &[Window] {
        self.windows
    }
    pub fn account(&self, id: usize) -> Ss<Account> {
        self.accounts.get(id).copied().ok_or(SsResult::Invalid)
    }
    pub fn total(&self, app: usize) -> Ss<Account> {
        self.totals.get(app).copied().ok_or(SsResult::Invalid)
    }
    pub fn missed(&self, id: usize) -> Ss<u32> {
        self.releases
            .get(id)
            .map(|r| r.misses)
            .ok_or(SsResult::Invalid)
    }
    pub fn phase(&self) -> Tick {
        self.phase
    }
    pub fn complete(&mut self, id: usize) -> Ss<Tick> {
        if id >= N || self.active & (1 << id) == 0 {
            return Err(SsResult::State);
        }
        let r = &mut self.releases[id];
        if r.complete || r.until == 0 {
            return Err(SsResult::State);
        }
        r.complete = true;
        r.due = 0;
        Ok(r.until)
    }
    // new() checks 0 < end[0] < ... < end[W-1] <= frame and W <= 128.
    // apply() advances up to the next edge, so at most one window can end.
    fn next_window(&self) -> Option<&Window> {
        self.windows.get(usize::from(self.window_index))
    }
    pub fn window_mask(&self) -> u32 {
        if W == 0 {
            return u32::MAX;
        }
        match self.next_window() {
            Some(w) if w.start <= self.phase => 1 << w.app,
            _ => 0,
        }
    }
    fn supplied(&self, id: usize, supply: u32) -> bool {
        let app = self.jobs[id].app;
        supply & (1 << app) != 0
            && self.totals[app as usize].remaining() != 0
            && self.accounts[id].remaining() != 0
            && !self.releases[id].complete
    }
    pub fn eligible(&self) -> u32 {
        let supply = self.window_mask();
        if supply == 0 {
            return 0;
        }
        let mut result = 0;
        let mut i = 0;
        while i < N {
            if self.supplied(i, supply) {
                result |= 1 << i;
            }
            i += 1;
        }
        result & self.active
    }
    pub fn next_event(&self, running: Option<usize>) -> Tick {
        let mut step = MAX_INTERVAL;
        if self.frame != 0 {
            step = self.frame - self.phase;
            if let Some(w) = self.next_window() {
                step = if w.start > self.phase {
                    w.start - self.phase
                } else {
                    w.start + w.length - self.phase
                };
            }
        }
        for a in self.accounts.iter().chain(self.totals.iter()) {
            if a.left != 0 {
                step = step.min(a.left);
            }
        }
        for (i, r) in self.releases.iter().enumerate() {
            if self.active & (1 << i) == 0 {
                continue;
            }
            if r.until != 0 {
                step = step.min(r.until);
            }
            if r.due != 0 {
                step = step.min(r.due);
            }
        }
        if let Some(i) = running.filter(|&v| v < N) {
            step = step
                .min(self.accounts[i].remaining())
                .min(self.totals[self.jobs[i].app as usize].remaining());
        }
        step
    }
    /// Bill only the interrupted job if it was still eligible at entry.
    /// An SVC may have completed it just before the pending context switch.
    /// The result also identifies the billed thread for the optional trace.
    #[inline]
    pub fn advance_sampled(
        &mut self,
        interrupted: Option<usize>,
        dt: Tick,
    ) -> Ss<(Option<usize>, Events)> {
        if interrupted.is_some_and(|id| id >= N) || dt == 0 {
            return Err(SsResult::Invalid);
        }
        let running = interrupted
            .filter(|&id| self.active & (1 << id) != 0 && self.supplied(id, self.window_mask()));
        // The next event is at least one tick away: phase is inside the
        // frame, inactive countdowns are skipped and a billed job has supply.
        // Longer, tickless intervals must still observe every boundary.
        if dt != 1 && dt > self.next_event(running) {
            return Err(SsResult::Invalid);
        }
        Ok((running, self.apply(running, dt)))
    }

    /// Strict interface for explicit charges. An ineligible job is an error.
    pub fn advance(&mut self, running: Option<usize>, dt: Tick) -> Ss<Events> {
        if running.is_some_and(|i| i >= N) || dt == 0 || dt > self.next_event(running) {
            return Err(SsResult::Invalid);
        }
        if running.is_some_and(|id| self.eligible() & (1 << id) == 0) {
            return Err(SsResult::State);
        }
        Ok(self.apply(running, dt))
    }

    fn apply(&mut self, running: Option<usize>, dt: Tick) -> Events {
        let mut events = Events::default();
        if let Some(id) = running {
            events.thread_exhausted = self.accounts[id].charge(dt);
            events.app_exhausted = self.totals[self.jobs[id].app as usize].charge(dt);
        }
        if self.frame != 0 {
            self.phase += dt;
            debug_assert!(self.phase <= self.frame);
            if self.phase == self.frame {
                self.phase = 0;
                self.window_index = 0;
            } else if let Some(window) = self.next_window() {
                let end = window.start + window.length;
                debug_assert!(self.phase <= end);
                if self.phase == end {
                    self.window_index += 1;
                }
            }
        }
        let mut app = 0;
        while app < A {
            self.totals[app].advance(self.apps[app], dt);
            app += 1;
        }
        let mut thread = 0;
        while thread < N {
            let i = thread;
            thread += 1;
            let j = &self.jobs[i];
            self.accounts[i].advance(j.limit, dt);
            if self.active & (1 << i) == 0 {
                continue;
            }
            let r = &mut self.releases[i];
            if r.due != 0 {
                r.due -= dt;
                if r.due == 0 && !r.complete {
                    r.misses = r.misses.saturating_add(1);
                    events.deadlines |= 1 << i;
                }
            }
            if r.until != 0 {
                r.until -= dt;
                if r.until == 0 {
                    r.until = j.period;
                    r.due = j.deadline;
                    r.complete = false;
                    events.releases |= 1 << i;
                }
            }
        }
        events
    }
}
